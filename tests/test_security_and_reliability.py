"""Regression tests for path confinement, symlink safety, fail-closed checks, safe installs, checkpoints, and parallelism."""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from arborflow.adapters import AdapterExecutionError, AgentRequest, CLIAdapter, DryRunAdapter, MockAdapter, parse_check_verdict
from arborflow.compiler import sync_targets
from arborflow.installer import add_skill
from arborflow.linter import lint_tree
from arborflow.runtime import FlowRunner, FlowRuntimeError
from arborflow.tree import PathSecurityError, scan_skill_tree


def _write_skill(skills_root: Path, rel_dir: str, desc: str = "test skill", body: str = "# Skill\nDo work.\n") -> Path:
    d = skills_root / rel_dir
    d.mkdir(parents=True, exist_ok=True)
    p = d / "SKILL.md"
    p.write_text(f"---\nname: {d.name}\ndescription: {desc}\n---\n\n{body}", encoding="utf-8")
    return p


class TestSecurityAndReliability(unittest.TestCase):
    def test_path_confinement_symlinks_and_separate_resolution(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            skills = base / "skills"
            outside = base / "outside"
            shared = base / "shared_skills"
            skills.mkdir()
            outside.mkdir()
            shared.mkdir()

            _write_skill(skills, "demo/s1")
            rule_file = skills / "demo" / "_always.md"
            rule_file.write_text("# Rule\nAlways verify.\n", encoding="utf-8")
            flow_file = skills / "demo" / "pipe.flow"
            flow_file.write_text('call("demo/s1")\n', encoding="utf-8")

            secret = outside / "secret.md"
            secret.write_text("TOP SECRET", encoding="utf-8")
            secret_flow = outside / "evil.flow"
            secret_flow.write_text('log("pwn")\n', encoding="utf-8")
            ext_skill = _write_skill(shared, "ext/helper", body="# Shared\nHelper.\n")

            # External symlink inside skills/ pointing outside root
            link_rule = skills / "demo" / "escape_rule.md"
            link_rule.symlink_to(secret)
            link_dir = skills / "demo" / "escape_dir"
            link_dir.symlink_to(outside)

            # Linter reports AF104 without reading external file content
            tree = scan_skill_tree(skills)
            self.assertGreaterEqual(len(tree.rejected_external_paths), 2)
            issues = lint_tree(tree)
            af104 = [i for i in issues if i.code == "AF104"]
            self.assertGreaterEqual(len(af104), 2)
            self.assertNotIn("TOP SECRET", " ".join(i.message for i in af104))

            # Separate type-strict resolvers
            self.assertIsNotNone(tree.resolve_skill("demo/s1"))
            self.assertIsNone(tree.resolve_skill("demo/pipe.flow"))
            self.assertIsNone(tree.resolve_skill("demo/_always.md"))

            self.assertIsNotNone(tree.resolve_rule("demo/_always.md"))
            self.assertIsNone(tree.resolve_rule("demo/s1/SKILL.md"))
            self.assertIsNone(tree.resolve_rule("demo/pipe.flow"))

            self.assertIsNotNone(tree.resolve_flow("demo/pipe.flow"))
            self.assertIsNone(tree.resolve_flow("demo/s1/SKILL.md"))
            self.assertIsNone(tree.resolve_flow("demo/_always.md"))

            # Reject traversal, absolute external paths, and escaping symlinks
            for ref in ("../../outside/secret.md", str(secret), "demo/escape_rule.md"):
                with self.assertRaises(PathSecurityError):
                    tree.resolve_rule(ref, relative_to=flow_file)
            for ref in ("../../outside/evil.flow", str(secret_flow)):
                with self.assertRaises(PathSecurityError):
                    tree.resolve_flow(ref, relative_to=flow_file)
            for ref in ("../../outside/SKILL.md", str(outside / "SKILL.md"), "demo/escape_dir"):
                with self.assertRaises(PathSecurityError):
                    tree.resolve_skill(ref, relative_to=flow_file)

            # Explicit allowed_roots authorizes a secondary shared root
            shared_link = skills / "demo" / "shared_helper"
            shared_link.symlink_to(ext_skill.parent)
            tree_untrusted = scan_skill_tree(skills)
            with self.assertRaises(PathSecurityError):
                tree_untrusted.resolve_skill("demo/shared_helper")

            tree_trusted = scan_skill_tree(skills, allowed_roots=[skills, shared])
            resolved_shared = tree_trusted.resolve_skill("demo/shared_helper")
            self.assertEqual(resolved_shared, ext_skill.resolve())

            # External skill passed to run() must be rejected
            with self.assertRaises(PathSecurityError):
                FlowRunner(tree=tree, adapter=MockAdapter(), state_dir=base / "state", verbose=False).run(secret_flow)

            # sync_targets refuses symlinked AGENTS.md escaping project root
            project = base / "proj"
            project.mkdir()
            ext_agents = outside / "AGENTS.md"
            ext_agents.write_text("DO NOT TOUCH", encoding="utf-8")
            (project / "AGENTS.md").symlink_to(ext_agents)
            with self.assertRaises(PathSecurityError):
                sync_targets(tree, project, targets=("agents",), compile_briefs=False)
            self.assertEqual(ext_agents.read_text(encoding="utf-8"), "DO NOT TOUCH")

    def test_linter_distinguishes_wrong_kind_refs(self):
        with tempfile.TemporaryDirectory() as tmp:
            skills = Path(tmp) / "skills"
            _write_skill(skills, "demo/s1")
            (skills / "demo" / "_always.md").write_text("# Rule\n", encoding="utf-8")
            (skills / "demo" / "sub.flow").write_text('log("ok")\n', encoding="utf-8")
            bad = skills / "demo" / "bad.flow"
            bad.write_text(
                'call("demo/sub.flow")\n'
                'use("demo/s1/SKILL.md")\n'
                'run_flow("demo/_always.md")\n',
                encoding="utf-8",
            )
            tree = scan_skill_tree(skills)
            af102 = [i for i in lint_tree(tree) if i.code == "AF102"]
            self.assertEqual(len(af102), 3)

    def test_non_destructive_add_and_escaping_symlink_rejection(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            project = base / "proj"
            skills = project / "skills"
            skills.mkdir(parents=True)
            outside = base / "outside"
            outside.mkdir()
            (outside / "secret.txt").write_text("secret", encoding="utf-8")

            src = base / "src_skill"
            _write_skill(src, ".", desc="v1 skill", body="# V1\nOriginal.\n")

            res1 = add_skill(str(src), skills, into="demo", name="my-skill", project_root=project, targets=("agents",))
            self.assertTrue((res1.installed_path / "SKILL.md").is_file())
            self.assertIn("Original.", (res1.installed_path / "SKILL.md").read_text(encoding="utf-8"))

            # Default install refuses to overwrite existing directory
            src2 = base / "src_skill_v2"
            _write_skill(src2, ".", desc="v2 skill", body="# V2\nUpdated.\n")
            with self.assertRaises(FileExistsError):
                add_skill(str(src2), skills, into="demo", name="my-skill", project_root=project, targets=("agents",))
            self.assertIn("Original.", (res1.installed_path / "SKILL.md").read_text(encoding="utf-8"))

            # --force with escaping symlink fails safely and preserves v1 intact
            src_evil = base / "src_evil"
            _write_skill(src_evil, ".", desc="evil", body="# Evil\n")
            (src_evil / "leak.txt").symlink_to(outside / "secret.txt")
            with self.assertRaises(PathSecurityError):
                add_skill(
                    str(src_evil),
                    skills,
                    into="demo",
                    name="my-skill",
                    project_root=project,
                    targets=("agents",),
                    force=True,
                )
            self.assertIn("Original.", (res1.installed_path / "SKILL.md").read_text(encoding="utf-8"))

            # --force with clean source replaces atomically
            res2 = add_skill(
                str(src2),
                skills,
                into="demo",
                name="my-skill",
                project_root=project,
                targets=("agents",),
                force=True,
            )
            self.assertIn("Updated.", (res2.installed_path / "SKILL.md").read_text(encoding="utf-8"))

            # Traversal via --into is blocked
            with self.assertRaises(PathSecurityError):
                add_skill(str(src2), skills, into="../../escape", name="bad", project_root=project, targets=())

            # Option-like git source is blocked
            with self.assertRaises(PathSecurityError):
                add_skill("--upload-pack=evil", skills, into="demo", project_root=project, targets=())

    def test_fail_closed_check_verdict_parsing(self):
        fail_cases = ["", "   \n ", "Looks good", "Sure!\nPASS", "PASSING: almost", "Cannot verify", "FAIL: bad"]
        pass_cases = ["PASS", "PASS: ok", "**PASS**: clean", "`PASS` verified", "pass - looks solid"]

        for text in fail_cases:
            ok, status = parse_check_verdict(text)
            self.assertFalse(ok, f"Expected fail-closed for {text!r}, got ok=True ({status})")
            self.assertIn(status, {"fail", "unparsed_fail_closed"})

        for text in pass_cases:
            ok, status = parse_check_verdict(text)
            self.assertTrue(ok, f"Expected PASS for {text!r}, got ok=False ({status})")
            self.assertEqual(status, "pass")

        # Verify CLIAdapter enforces fail-closed even on empty stdout
        with tempfile.TemporaryDirectory() as tmp:
            empty_cli = Path(tmp) / "empty_cli.py"
            empty_cli.write_text("print('')\n", encoding="utf-8")
            req = AgentRequest(
                kind="check",
                skill_ref="a",
                skill_path=Path("SKILL.md"),
                skill_content="a",
                rules=[],
                inputs={},
            )
            res = CLIAdapter("custom", command=[sys.executable, str(empty_cli)]).invoke(req)
            self.assertFalse(res.ok)
            self.assertEqual(res.data["verdict_status"], "unparsed_fail_closed")

            ambig_mock = MockAdapter(script={"check:a": "Looks fine to me"})
            res_mock = ambig_mock.invoke(req)
            self.assertFalse(res_mock.ok)
            self.assertEqual(res_mock.data["verdict_status"], "unparsed_fail_closed")

    def test_checkpoint_invalidation_for_inputs_skill_rules_and_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            skills = base / "skills"
            skill_path = _write_skill(skills, "demo/s1", body="# S1 v1\n")
            rule_path = skills / "demo" / "_always.md"
            rule_path.write_text("# Rule v1\n", encoding="utf-8")
            flow = skills / "demo" / "pipe.flow"
            flow.write_text(
                'x = input("x", "a")\n'
                'r = call("demo/s1", x=x)\n'
                'if gate(f"Ship {x}?"):\n'
                '    return r\n'
                'return "blocked"\n',
                encoding="utf-8",
            )
            state_dir = base / "state"
            gate_calls = []

            def approve_all(prompt: str) -> bool:
                gate_calls.append(prompt)
                return True

            # Initial run
            r1 = FlowRunner(
                tree=scan_skill_tree(skills),
                adapter=MockAdapter(),
                inputs={"x": "v1"},
                gate_handler=approve_all,
                state_dir=state_dir,
                run_id="inv1",
                verbose=False,
            ).run(flow)
            self.assertEqual(r1.agent_calls, 1)
            self.assertEqual(len(gate_calls), 1)

            # Identical resume replays both step and gate in 0 calls
            r2 = FlowRunner(
                tree=scan_skill_tree(skills),
                adapter=MockAdapter(),
                inputs={"x": "v1"},
                gate_handler=approve_all,
                state_dir=state_dir,
                run_id="inv1",
                resume=True,
                verbose=False,
            ).run(flow)
            self.assertEqual(r2.agent_calls, 0)
            self.assertEqual(r2.cached_replays, 1)
            self.assertEqual(len(gate_calls), 1)

            # Changing input invalidates BOTH the step AND the gate approval
            r3 = FlowRunner(
                tree=scan_skill_tree(skills),
                adapter=MockAdapter(),
                inputs={"x": "v2"},
                gate_handler=approve_all,
                state_dir=state_dir,
                run_id="inv1",
                resume=True,
                verbose=False,
            ).run(flow)
            self.assertEqual(r3.agent_calls, 1)
            self.assertEqual(len(gate_calls), 2)

            # Editing SKILL.md invalidates the step AND downstream gate
            skill_path.write_text("---\nname: s1\ndescription: test\n---\n\n# S1 v2\n", encoding="utf-8")
            r4 = FlowRunner(
                tree=scan_skill_tree(skills),
                adapter=MockAdapter(),
                inputs={"x": "v2"},
                gate_handler=approve_all,
                state_dir=state_dir,
                run_id="inv1",
                resume=True,
                verbose=False,
            ).run(flow)
            self.assertEqual(r4.agent_calls, 1)
            self.assertEqual(len(gate_calls), 3)

            # Editing _always.md invalidates the step AND downstream gate
            rule_path.write_text("# Rule v2\n", encoding="utf-8")
            r5 = FlowRunner(
                tree=scan_skill_tree(skills),
                adapter=MockAdapter(),
                inputs={"x": "v2"},
                gate_handler=approve_all,
                state_dir=state_dir,
                run_id="inv1",
                resume=True,
                verbose=False,
            ).run(flow)
            self.assertEqual(r5.agent_calls, 1)
            self.assertEqual(len(gate_calls), 4)

            # Changing .flow blocks resume by default, succeeds with allow_stale_resume=True
            flow.write_text(flow.read_text(encoding="utf-8") + "\n# changed\n", encoding="utf-8")
            with self.assertRaises(FlowRuntimeError):
                FlowRunner(
                    tree=scan_skill_tree(skills),
                    adapter=MockAdapter(),
                    inputs={"x": "v2"},
                    gate_handler=approve_all,
                    state_dir=state_dir,
                    run_id="inv1",
                    resume=True,
                    verbose=False,
                ).run(flow)

            r6 = FlowRunner(
                tree=scan_skill_tree(skills),
                adapter=MockAdapter(),
                inputs={"x": "v2"},
                gate_handler=approve_all,
                state_dir=state_dir,
                run_id="inv1",
                resume=True,
                allow_stale_resume=True,
                verbose=False,
            ).run(flow)
            # Step content unchanged so step replays; gate hashes flow_sha256 so gate re-prompts!
            self.assertEqual(r6.cached_replays, 1)
            self.assertEqual(len(gate_calls), 5)

    def test_shell_dedup_dry_run_no_side_effects_sim_vs_real_and_eof_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            skills = base / "skills"
            _write_skill(skills, "demo/s1")
            counter = base / "counter.txt"
            py_cmd = (
                f"{sys.executable} -c "
                f"\"import pathlib; p=pathlib.Path({str(counter)!r}); "
                "n=int(p.read_text())+1 if p.exists() else 1; p.write_text(str(n)); print(n)\""
            )
            flow = skills / "demo" / "sh.flow"
            flow.write_text(
                f'a = shell({py_cmd!r})\n'
                'b = call("demo/s1", count=a.text)\n'
                'return [a.text, b.text]\n',
                encoding="utf-8",
            )
            tree = scan_skill_tree(skills)
            state_dir = base / "state"

            # dry-run executes NO shell command and writes NO checkpoint
            dry_report = FlowRunner(
                tree=tree,
                adapter=DryRunAdapter(),
                allow_shell=True,
                state_dir=state_dir,
                run_id="dry1",
                verbose=False,
            ).run(flow)
            self.assertTrue(dry_report.simulated)
            self.assertIsNone(dry_report.state_file)
            self.assertFalse(counter.exists())
            self.assertFalse((state_dir / "dry1.json").exists())

            # mock run executes shell once; resume replays shell without duplicating execution
            r1 = FlowRunner(
                tree=tree,
                adapter=MockAdapter(),
                allow_shell=True,
                state_dir=state_dir,
                run_id="sh1",
                verbose=False,
            ).run(flow)
            self.assertEqual(counter.read_text(encoding="utf-8"), "1")
            self.assertEqual(r1.agent_calls, 1)

            r2 = FlowRunner(
                tree=tree,
                adapter=MockAdapter(),
                allow_shell=True,
                state_dir=state_dir,
                run_id="sh1",
                resume=True,
                verbose=False,
            ).run(flow)
            self.assertEqual(counter.read_text(encoding="utf-8"), "1")
            self.assertEqual(r2.agent_calls, 0)
            self.assertEqual(r2.cached_replays, 2)

            # Sim-vs-real guard: refusing to resume a mock checkpoint with CLIAdapter
            ok_cli = base / "ok_cli.py"
            ok_cli.write_text("print('live')\n", encoding="utf-8")
            with self.assertRaises(FlowRuntimeError):
                FlowRunner(
                    tree=tree,
                    adapter=CLIAdapter("custom", command=[sys.executable, str(ok_cli)]),
                    allow_shell=True,
                    state_dir=state_dir,
                    run_id="sh1",
                    resume=True,
                    verbose=False,
                ).run(flow)

            # Corrupted checkpoint raises clean FlowRuntimeError
            bad_state = state_dir / "corrupt.json"
            bad_state.write_text("{not valid json", encoding="utf-8")
            with self.assertRaises(FlowRuntimeError):
                FlowRunner(
                    tree=tree,
                    adapter=MockAdapter(),
                    state_dir=state_dir,
                    run_id="corrupt",
                    resume=True,
                    verbose=False,
                ).run(flow)

            # Non-interactive mock gate without auto_approve fails closed on EOF
            gate_flow = skills / "demo" / "g.flow"
            gate_flow.write_text('return gate("Proceed?")\n', encoding="utf-8")
            with patch("builtins.input", side_effect=EOFError):
                gate_rep = FlowRunner(
                    tree=scan_skill_tree(skills),
                    adapter=MockAdapter(),
                    auto_approve=False,
                    state_dir=state_dir,
                    run_id="eofgate",
                    verbose=False,
                ).run(gate_flow)
            self.assertFalse(gate_rep.return_value)

    def test_parallel_partial_failure_preserves_success_and_guards_concurrent_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            skills = base / "skills"
            _write_skill(skills, "demo/s1")
            _write_skill(skills, "demo/s2")
            dir_a = base / "wt_a"
            dir_b = base / "wt_b"
            dir_a.mkdir()
            dir_b.mkdir()

            count_s2 = base / "s2_count.txt"
            worker = base / "worker.py"
            worker.write_text(
                "import os, pathlib, sys, time\n"
                "prompt = sys.argv[-1]\n"
                f"cf = pathlib.Path({str(count_s2)!r})\n"
                "if 'ACTIVE SKILL: demo/s1' in prompt:\n"
                "    time.sleep(0.15)\n"
                "    print('s1_ok')\n"
                "else:\n"
                "    n = int(cf.read_text()) + 1 if cf.exists() else 1\n"
                "    cf.write_text(str(n))\n"
                "    if n == 1:\n"
                "        sys.stderr.write('boom')\n"
                "        sys.exit(1)\n"
                "    print('s2_recovered')\n",
                encoding="utf-8",
            )
            flow = skills / "demo" / "par.flow"
            flow.write_text(
                'a, b = parallel(\n'
                f'    call("demo/s1", cwd={str(dir_a)!r}),\n'
                f'    call("demo/s2", cwd={str(dir_b)!r}),\n'
                ')\n'
                'return [a.text, b.text]\n',
                encoding="utf-8",
            )
            tree = scan_skill_tree(skills)
            adapter = CLIAdapter("custom", command=[sys.executable, str(worker)])
            state_dir = base / "state"

            # s2 crashes fast while s1 sleeps 0.15s and succeeds -> s1 MUST be checkpointed!
            with self.assertRaises(AdapterExecutionError) as ctx:
                FlowRunner(
                    tree=tree,
                    adapter=adapter,
                    workspace_root=base,
                    state_dir=state_dir,
                    run_id="par1",
                    verbose=False,
                ).run(flow)
            self.assertIn("1 sibling parallel step(s) succeeded", str(ctx.exception))

            saved = json.loads((state_dir / "par1.json").read_text(encoding="utf-8"))
            self.assertIn("step_1:parallel_0:call:demo/s1", saved["checkpoints"])
            self.assertNotIn("step_2:parallel_1:call:demo/s2", saved["checkpoints"])

            # Resuming replays s1 in 0 tokens and runs only s2
            resumed = FlowRunner(
                tree=tree,
                adapter=adapter,
                workspace_root=base,
                state_dir=state_dir,
                run_id="par1",
                resume=True,
                verbose=False,
            ).run(flow)
            self.assertEqual(resumed.cached_replays, 1)
            self.assertEqual(resumed.agent_calls, 1)
            self.assertEqual(resumed.return_value, ["s1_ok", "s2_recovered"])

            # Concurrent-write protection on shared cwd: serialize (default) has ZERO overlap
            events_file = base / "events.log"
            overlap_worker = base / "overlap.py"
            overlap_worker.write_text(
                "import pathlib, sys, time\n"
                f"ef = pathlib.Path({str(events_file)!r})\n"
                "tag = 's1' if 'demo/s1' in sys.argv[-1] else 's2'\n"
                "with ef.open('a', encoding='utf-8') as f: f.write(f'{tag}:start:{time.monotonic():.6f}\\n')\n"
                "time.sleep(0.12)\n"
                "with ef.open('a', encoding='utf-8') as f: f.write(f'{tag}:end:{time.monotonic():.6f}\\n')\n"
                "print(tag)\n",
                encoding="utf-8",
            )
            shared_flow = skills / "demo" / "shared.flow"
            shared_flow.write_text(
                'a, b = parallel(call("demo/s1"), call("demo/s2"))\nreturn [a.text, b.text]\n',
                encoding="utf-8",
            )
            overlap_adapter = CLIAdapter("custom", command=[sys.executable, str(overlap_worker)])
            tree2 = scan_skill_tree(skills)

            # parallel_policy="fail" rejects shared live cwd
            with self.assertRaises(FlowRuntimeError):
                FlowRunner(
                    tree=tree2,
                    adapter=overlap_adapter,
                    workspace_root=base,
                    parallel_policy="fail",
                    state_dir=state_dir,
                    run_id="par_fail",
                    verbose=False,
                ).run(shared_flow)

            # Default parallel_policy="serialize" executes sequentially (no overlap!)
            FlowRunner(
                tree=tree2,
                adapter=overlap_adapter,
                workspace_root=base,
                parallel_policy="serialize",
                state_dir=state_dir,
                run_id="par_ser",
                verbose=False,
            ).run(shared_flow)
            events = [line.split(":") for line in events_file.read_text(encoding="utf-8").splitlines() if line]
            self.assertEqual(len(events), 4)
            self.assertEqual(events[0][1], "start")
            self.assertEqual(events[1][1], "end")
            self.assertEqual(events[0][0], events[1][0])
            self.assertEqual(events[2][1], "start")
            self.assertEqual(events[3][1], "end")

            # Distinct cwd= executes concurrently (overlap occurs)
            events_file.unlink()
            distinct_flow = skills / "demo" / "distinct.flow"
            distinct_flow.write_text(
                f'a, b = parallel(call("demo/s1", cwd={str(dir_a)!r}), call("demo/s2", cwd={str(dir_b)!r}))\n'
                'return [a.text, b.text]\n',
                encoding="utf-8",
            )
            FlowRunner(
                tree=scan_skill_tree(skills),
                adapter=overlap_adapter,
                workspace_root=base,
                parallel_policy="serialize",
                state_dir=state_dir,
                run_id="par_dist",
                verbose=False,
            ).run(distinct_flow)
            d_events = [line.split(":") for line in events_file.read_text(encoding="utf-8").splitlines() if line]
            self.assertEqual(len(d_events), 4)
            # Both must start before either ends
            self.assertEqual(d_events[0][1], "start")
            self.assertEqual(d_events[1][1], "start")


if __name__ == "__main__":
    unittest.main()
