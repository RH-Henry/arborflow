"""Tests for the 0-token workflow runtime, parallel execution, and checkpoint resume."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

from arborflow.adapters import AdapterExecutionError, AgentRequest, CLIAdapter, MockAdapter
from arborflow.runtime import BudgetExceededError, FlowRunner
from arborflow.tree import scan_skill_tree


EXAMPLE_SKILLS = Path(__file__).resolve().parent.parent / "examples" / "blender-pipeline" / "skills"
EXAMPLE_FLOW = EXAMPLE_SKILLS / "3d" / "blender" / "asset.flow"


class TestRuntime(unittest.TestCase):
    def test_blender_pipeline_with_retry_and_parallel(self):
        tree = scan_skill_tree(EXAMPLE_SKILLS)
        # Fail topology check once, then pass on second attempt
        adapter = MockAdapter(
            script={
                "check:3d/blender/2.topology": [
                    {"ok": False, "text": "FAIL: found 4 n-gons"},
                    {"ok": True, "text": "PASS: clean quads, 11,400 tris"},
                ]
            }
        )
        with tempfile.TemporaryDirectory() as tmp:
            runner = FlowRunner(
                tree=tree,
                adapter=adapter,
                inputs={"asset": "cyberpunk lantern", "max_polys": 12000},
                auto_approve=True,
                state_dir=Path(tmp),
                run_id="test-run-1",
                verbose=False,
            )
            report = runner.run(EXAMPLE_FLOW)

            # 1 modeling + 2 topology calls + 2 topology checks + 2 parallel (mat, lights) + 1 rendering = 8 calls
            self.assertEqual(report.agent_calls, 8)
            self.assertGreater(report.control_ops, 10)
            self.assertEqual(report.cached_replays, 0)
            self.assertTrue((Path(tmp) / "test-run-1.json").is_file())

            # Resuming the completed run should replay ALL 8 calls in 0 tokens!
            runner_resume = FlowRunner(
                tree=tree,
                adapter=adapter,
                inputs={"asset": "cyberpunk lantern", "max_polys": 12000},
                auto_approve=True,
                state_dir=Path(tmp),
                run_id="test-run-1",
                resume=True,
                verbose=False,
            )
            resumed = runner_resume.run(EXAMPLE_FLOW)
            self.assertEqual(resumed.agent_calls, 0)
            self.assertEqual(resumed.cached_replays, 8)
            self.assertEqual(resumed.tokens_in, 0)

    def test_gate_rejection_skips_rendering(self):
        tree = scan_skill_tree(EXAMPLE_SKILLS)
        adapter = MockAdapter()
        with tempfile.TemporaryDirectory() as tmp:
            runner = FlowRunner(
                tree=tree,
                adapter=adapter,
                gate_handler=lambda prompt: False,
                state_dir=Path(tmp),
                verbose=False,
            )
            report = runner.run(EXAMPLE_FLOW)
            # Skips rendering step -> returns "paused"
            self.assertEqual(report.return_value, "paused")
            # 1 modeling + 1 topology + 1 check + 2 parallel = 5 calls
            self.assertEqual(report.agent_calls, 5)

    def test_per_step_tier_and_model_routing_commands(self):
        req_claude = AgentRequest(
            kind="call",
            skill_ref="demo/step",
            skill_path=Path("SKILL.md"),
            skill_content="hi",
            rules=[],
            inputs={},
            tier="pro",
            effort="high",
        )
        cmd_claude = CLIAdapter("claude").build_command(req_claude, "PROMPT")
        self.assertEqual(cmd_claude, ["claude", "-p", "--model", "opus", "--effort", "high", "PROMPT"])

        req_gemini = AgentRequest(
            kind="check",
            skill_ref="demo/step",
            skill_path=Path("SKILL.md"),
            skill_content="hi",
            rules=[],
            inputs={},
            tier="fast",
        )
        cmd_gemini = CLIAdapter("gemini").build_command(req_gemini, "PROMPT")
        self.assertEqual(cmd_gemini, ["gemini", "-m", "gemini-2.5-flash-lite", "-p", "PROMPT"])

        cmd_codex = CLIAdapter("codex").build_command(req_gemini, "PROMPT")
        self.assertEqual(cmd_codex, ["codex", "exec", "--model", "gpt-5-mini", "PROMPT"])

    def test_max_calls_budget_cap_and_continuous_override(self):
        tree = scan_skill_tree(EXAMPLE_SKILLS)
        with tempfile.TemporaryDirectory() as tmp:
            runner_capped = FlowRunner(
                tree=tree,
                adapter=MockAdapter(),
                auto_approve=True,
                max_calls=2,
                state_dir=Path(tmp),
                run_id="cap-run",
                verbose=False,
            )
            with self.assertRaises(BudgetExceededError):
                runner_capped.run(EXAMPLE_FLOW)
            # Checkpoint must be saved so user can resume
            self.assertTrue((Path(tmp) / "cap-run.json").is_file())

            # Continuous mode lifts the cap
            runner_cont = FlowRunner(
                tree=tree,
                adapter=MockAdapter(),
                auto_approve=True,
                max_calls=2,
                continuous=True,
                state_dir=Path(tmp),
                verbose=False,
            )
            report = runner_cont.run(EXAMPLE_FLOW)
            self.assertEqual(report.agent_calls, 6)

    def test_cli_crash_and_sigkill_never_checkpointed_and_resumes_cleanly(self):
        """Regression test for BENCHMARK_REPORT.md §5.2: exit!=0 and SIGKILL must never poison checkpoints."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "skills"
            for step in ("s1", "s2", "s3"):
                d = root / step
                d.mkdir(parents=True)
                (d / "SKILL.md").write_text(f"---\nname: {step}\ndescription: step {step}\n---\n# {step}\n", encoding="utf-8")
            flow = root / "pipe.flow"
            flow.write_text('a = call("s1")\nb = call("s2", prev=a)\nc = call("s3", prev=b)\nreturn c\n', encoding="utf-8")
            tree = scan_skill_tree(root)

            # Helper CLI script that crashes once on the 3rd invocation (first with exit 1, or SIGKILL)
            for mode in ("exit1", "sigkill"):
                counter_file = Path(tmp) / f"count_{mode}.txt"
                crash_script = Path(tmp) / f"adapter_{mode}.py"
                crash_script.write_text(
                    "import os, signal, sys\n"
                    f"cf = {str(counter_file)!r}\n"
                    "n = int(open(cf).read()) + 1 if os.path.exists(cf) else 1\n"
                    "open(cf, 'w').write(str(n))\n"
                    "if n == 3:\n"
                    + ("    os.kill(os.getpid(), signal.SIGKILL)\n" if mode == "sigkill" else "    sys.stderr.write('transient 429')\n    sys.exit(1)\n")
                    + "print(f'ok_call_{n}')\n",
                    encoding="utf-8",
                )
                adapter = CLIAdapter("custom", command=[sys.executable, str(crash_script)])
                state_dir = Path(tmp) / f"state_{mode}"

                runner1 = FlowRunner(tree=tree, adapter=adapter, state_dir=state_dir, run_id="r1", verbose=False)
                with self.assertRaises(AdapterExecutionError):
                    runner1.run(flow)

                saved = json.loads((state_dir / "r1.json").read_text(encoding="utf-8"))
                # ONLY steps 1 and 2 must be checkpointed — step 3 MUST NOT be poisoned!
                self.assertEqual(len(saved["checkpoints"]), 2)
                self.assertNotIn("step_3:call:s3", saved["checkpoints"])

                # Resuming replays steps 1 & 2 in 0 tokens and executes step 3 cleanly!
                runner2 = FlowRunner(tree=tree, adapter=adapter, state_dir=state_dir, run_id="r1", resume=True, verbose=False)
                resumed = runner2.run(flow)
                self.assertEqual(resumed.cached_replays, 2)
                self.assertEqual(resumed.agent_calls, 1)
                self.assertEqual(resumed.return_value.text, "ok_call_4")

    def test_multiple_run_flow_calls_do_not_collide(self):
        """Regression test for BENCHMARK_REPORT.md §6.3: two run_flow() calls get distinct checkpoint files."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "skills"
            (root / "a").mkdir(parents=True)
            (root / "a" / "SKILL.md").write_text("---\nname: a\ndescription: a\n---\n# a\n", encoding="utf-8")
            (root / "sub1.flow").write_text('return call("a", tag="one")\n', encoding="utf-8")
            (root / "sub2.flow").write_text('return call("a", tag="two")\n', encoding="utf-8")
            main_flow = root / "main.flow"
            main_flow.write_text('x = run_flow("sub1.flow")\ny = run_flow("sub2.flow")\nreturn [x.text, y.text]\n', encoding="utf-8")

            tree = scan_skill_tree(root)
            state_dir = Path(tmp) / "state"
            r1 = FlowRunner(tree=tree, adapter=MockAdapter(), state_dir=state_dir, run_id="m1", verbose=False).run(main_flow)
            self.assertEqual(r1.agent_calls, 2)
            self.assertTrue((state_dir / "m1_sub1_sub1.json").is_file())
            self.assertTrue((state_dir / "m1_sub2_sub2.json").is_file())

            r2 = FlowRunner(tree=tree, adapter=MockAdapter(), state_dir=state_dir, run_id="m1", resume=True, verbose=False).run(main_flow)
            self.assertEqual(r2.agent_calls, 0)
            self.assertEqual(r2.cached_replays, 2)

    def test_cli_adapter_parses_real_api_json_usage(self):
        """Regression test for BENCHMARK_REPORT.md §6.1: parse native JSON/JSONL API token & cache usage."""
        req = AgentRequest(
            kind="check",
            skill_ref="demo/s",
            skill_path=Path("SKILL.md"),
            skill_content="hi",
            rules=[],
            inputs={},
            tier="fast",
        )
        cmd_claude = CLIAdapter("claude", json_usage=True).build_command(req, "P")
        self.assertIn("--output-format", cmd_claude)
        self.assertIn("json", cmd_claude)

        cmd_codex = CLIAdapter("codex", json_usage=True).build_command(req, "P")
        self.assertIn("--json", cmd_codex)

        with tempfile.TemporaryDirectory() as tmp:
            fake_claude = Path(tmp) / "fake_claude.py"
            fake_claude.write_text(
                "import json\n"
                "print(json.dumps({\n"
                "    'type': 'result',\n"
                "    'result': 'PASS: all checks green',\n"
                "    'usage': {'input_tokens': 412, 'output_tokens': 38, 'cache_read_input_tokens': 1200, 'cache_creation_input_tokens': 300}\n"
                "}))\n",
                encoding="utf-8",
            )
            adapter = CLIAdapter("custom", command=[sys.executable, str(fake_claude)], json_usage=True)
            res = adapter.invoke(req)
            self.assertTrue(res.ok)
            self.assertEqual(res.text, "PASS: all checks green")
            self.assertEqual(res.usage_source, "api")
            self.assertEqual(res.tokens_in, 412)
            self.assertEqual(res.tokens_out, 38)
            self.assertEqual(res.cache_read_tokens, 1200)
            self.assertEqual(res.cache_write_tokens, 300)

    def test_run_flow_exhausted_budget_zero_does_not_become_unlimited(self):
        """Edge case #1: remaining_calls == 0 must stay 0 (blocked), never coerced to None/unlimited."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "skills"
            (root / "a").mkdir(parents=True)
            (root / "a" / "SKILL.md").write_text("---\nname: a\ndescription: a\n---\n# a\n", encoding="utf-8")
            (root / "sub.flow").write_text('return call("a")\n', encoding="utf-8")
            main_flow = root / "main.flow"
            main_flow.write_text('x = call("a")\ny = run_flow("sub.flow")\nreturn y\n', encoding="utf-8")

            tree = scan_skill_tree(root)
            runner = FlowRunner(
                tree=tree,
                adapter=MockAdapter(),
                max_calls=1,
                state_dir=Path(tmp) / "state",
                verbose=False,
            )
            with self.assertRaises(BudgetExceededError):
                runner.run(main_flow)

    def test_resolve_adapter_propagates_json_usage(self):
        """Edge case #2: per-step adapter override inherits parent json_usage and timeout."""
        tree = scan_skill_tree(EXAMPLE_SKILLS)
        parent = CLIAdapter("claude", timeout=120, json_usage=True)
        runner = FlowRunner(tree=tree, adapter=parent, verbose=False)
        resolved = runner._resolve_adapter("codex")
        self.assertIsInstance(resolved, CLIAdapter)
        self.assertTrue(resolved.json_usage)
        self.assertEqual(resolved.timeout, 120)

    def test_usage_source_becomes_mixed_when_api_and_estimated_coexist(self):
        """Edge case #3: mixing api and estimated calls sets report.usage_source == 'mixed'."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "skills"
            (root / "a").mkdir(parents=True)
            (root / "a" / "SKILL.md").write_text("---\nname: a\ndescription: a\n---\n# a\n", encoding="utf-8")
            flow = root / "mix.flow"
            flow.write_text('x = call("a")\ny = call("a")\nreturn y\n', encoding="utf-8")

            counter = Path(tmp) / "n.txt"
            script = Path(tmp) / "mix_cli.py"
            script.write_text(
                "import json, os\n"
                f"cf = {str(counter)!r}\n"
                "n = int(open(cf).read()) + 1 if os.path.exists(cf) else 1\n"
                "open(cf, 'w').write(str(n))\n"
                "if n == 1:\n"
                "    print(json.dumps({'result': 'ok1', 'usage': {'input_tokens': 50, 'output_tokens': 10}}))\n"
                "else:\n"
                "    print('plain text ok2')\n",
                encoding="utf-8",
            )
            adapter = CLIAdapter("custom", command=[sys.executable, str(script)])
            report = FlowRunner(
                tree=scan_skill_tree(root),
                adapter=adapter,
                state_dir=Path(tmp) / "state",
                verbose=False,
            ).run(flow)
            self.assertEqual(report.usage_source, "mixed")

    def test_jsonl_usage_sums_events_extracts_thinking_and_enforces_cache_budget(self):
        """Edge case #4: JSONL streams sum multiple usage events, extract thinking_tokens, and count cache in max_tokens."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "skills"
            (root / "a").mkdir(parents=True)
            (root / "a" / "SKILL.md").write_text("---\nname: a\ndescription: a\n---\n# a\n", encoding="utf-8")
            flow = root / "jsonl.flow"
            flow.write_text('x = call("a")\ny = call("a")\nreturn y\n', encoding="utf-8")

            fake_codex = Path(tmp) / "fake_codex.py"
            fake_codex.write_text(
                "import json\n"
                "print(json.dumps({'event': 'turn1', 'usage': {'input_tokens': 2100, 'output_tokens': 20, 'reasoning_tokens': 300, 'cached_input_tokens': 2000}}))\n"
                "print(json.dumps({'event': 'turn2', 'result': 'done', 'usage': {'input_tokens': 50, 'output_tokens': 30, 'output_tokens_details': {'reasoning_tokens': 150}, 'cache_creation_input_tokens': 400}}))\n",
                encoding="utf-8",
            )
            adapter = CLIAdapter("custom", command=[sys.executable, str(fake_codex)], json_usage=True)
            req = AgentRequest(kind="call", skill_ref="a", skill_path=root / "a" / "SKILL.md", skill_content="a", rules=[], inputs={})
            res = adapter.invoke(req)
            self.assertEqual(res.usage_source, "api")
            # turn1: 2100 - 2000 cached = 100 uncached; turn2: 50 uncached -> 150 total uncached
            self.assertEqual(res.tokens_in, 150)
            self.assertEqual(res.tokens_out, 50)
            self.assertEqual(res.thinking_tokens, 450)
            self.assertEqual(res.cache_read_tokens, 2000)
            self.assertEqual(res.cache_write_tokens, 400)

            # Total tokens after call 1 = 150 + 50 + 450 + 2000 + 400 = 3050 -> must trip max_tokens=1000 before call 2!
            runner = FlowRunner(
                tree=scan_skill_tree(root),
                adapter=adapter,
                max_tokens=1000,
                state_dir=Path(tmp) / "state",
                verbose=False,
            )
            with self.assertRaises(BudgetExceededError):
                runner.run(flow)


if __name__ == "__main__":
    unittest.main()
