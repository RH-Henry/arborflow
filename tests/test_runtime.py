"""Tests for the 0-token workflow runtime, parallel execution, and checkpoint resume."""

import tempfile
import unittest
from pathlib import Path

from arborflow.adapters import AgentRequest, CLIAdapter, MockAdapter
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


if __name__ == "__main__":
    unittest.main()
