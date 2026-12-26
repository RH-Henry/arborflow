"""End-to-end CLI, security, cycle detection, and multi-domain benchmark tests."""

import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from arborflow.adapters import MockAdapter
from arborflow.cli import main
from arborflow.linter import lint_tree
from arborflow.runtime import FlowRunner, FlowRuntimeError
from arborflow.tree import scan_skill_tree


REPO_ROOT = Path(__file__).resolve().parent.parent
BLENDER_SKILLS = REPO_ROOT / "examples" / "blender-pipeline" / "skills"
BLENDER_FLOW = BLENDER_SKILLS / "3d" / "blender" / "asset.flow"
BLENDER_DEMO = REPO_ROOT / "examples" / "blender-pipeline" / "demo-retry.json"
STUDIO_SKILLS = REPO_ROOT / "examples" / "studio-workspace" / "skills"


class TestCLIAndEdgeCases(unittest.TestCase):
    def test_studio_workspace_lints_cleanly(self):
        tree = scan_skill_tree(STUDIO_SKILLS)
        self.assertEqual(len(tree.skills), 13)
        self.assertEqual(len(tree.flows), 2)
        errors = [i for i in lint_tree(tree) if i.severity == "error"]
        self.assertEqual(errors, [])

    def test_cli_init_check_sync_stats_and_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            skills_root = Path(tmp) / "skills"
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = main(["init", "--root", str(skills_root)])
            self.assertEqual(rc, 0)
            self.assertTrue((skills_root / "demo" / "pipeline.flow").is_file())

            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(["check", "--root", str(skills_root)]), 0)
                self.assertEqual(
                    main(["sync", "--root", str(skills_root), "--project", tmp, "--targets", "agents,claude,cursor"]),
                    0,
                )
                self.assertEqual(main(["stats", "--root", str(skills_root), "--project", tmp]), 0)

            self.assertTrue((Path(tmp) / "AGENTS.md").is_file())
            self.assertTrue((Path(tmp) / "CLAUDE.md").is_file())
            self.assertTrue((Path(tmp) / ".cursor" / "rules" / "arborflow.mdc").is_file())

    def test_cli_blender_retry_script_and_dry_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_buf = io.StringIO()
            err_buf = io.StringIO()
            with redirect_stdout(out_buf), redirect_stderr(err_buf):
                rc = main(
                    [
                        "run",
                        str(BLENDER_FLOW),
                        "--root",
                        str(BLENDER_SKILLS),
                        "--adapter",
                        "mock",
                        "--mock-script",
                        str(BLENDER_DEMO),
                        "--input",
                        "asset=mecha helmet",
                        "--auto-approve",
                        "--run-id",
                        "ci-demo-1",
                    ]
                )
            self.assertEqual(rc, 0)
            self.assertIn("Agent calls       : 8", out_buf.getvalue())
            self.assertIn("Topology attempt 1 failed, retrying...", err_buf.getvalue())
            self.assertIn("Topology approved on attempt 2", err_buf.getvalue())

            # Clean up checkpoint created inside examples/blender-pipeline/.arborflow
            state_dir = REPO_ROOT / "examples" / "blender-pipeline" / ".arborflow"
            if state_dir.exists():
                for f in state_dir.rglob("*"):
                    if f.is_file():
                        f.unlink()

            dry_buf = io.StringIO()
            with redirect_stdout(dry_buf), redirect_stderr(io.StringIO()):
                rc_dry = main(["run", str(BLENDER_FLOW), "--root", str(BLENDER_SKILLS), "--adapter", "dry-run"])
            self.assertEqual(rc_dry, 0)
            self.assertIn("Tokens (in / out) : 0 / 0", dry_buf.getvalue())

    def test_shell_blocked_by_default_and_allowed_with_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "skills"
            root.mkdir()
            flow = root / "sh.flow"
            flow.write_text('res = shell("echo hello-arborflow")\nreturn res.text\n', encoding="utf-8")
            tree = scan_skill_tree(root)

            runner_blocked = FlowRunner(tree=tree, adapter=MockAdapter(), allow_shell=False, state_dir=Path(tmp) / "s", verbose=False)
            with self.assertRaises(FlowRuntimeError):
                runner_blocked.run(flow)

            runner_ok = FlowRunner(tree=tree, adapter=MockAdapter(), allow_shell=True, state_dir=Path(tmp) / "s", verbose=False)
            report = runner_ok.run(flow)
            self.assertEqual(report.return_value, "hello-arborflow")

    def test_linter_detects_circular_run_flow(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "skills"
            root.mkdir()
            (root / "a.flow").write_text('run_flow("b.flow")\n', encoding="utf-8")
            (root / "b.flow").write_text('run_flow("a.flow")\n', encoding="utf-8")
            tree = scan_skill_tree(root)
            codes = {i.code for i in lint_tree(tree)}
            self.assertIn("AF103", codes)

    def test_while_loop_hard_safety_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "skills"
            root.mkdir()
            flow = root / "inf.flow"
            flow.write_text("x = 0\nwhile x < 100:\n    x += 1\n", encoding="utf-8")
            tree = scan_skill_tree(root)
            runner = FlowRunner(tree=tree, adapter=MockAdapter(), max_loop_iters=5, state_dir=Path(tmp) / "s", verbose=False)
            with self.assertRaises(FlowRuntimeError):
                runner.run(flow)

    def test_cli_add_local_skill_auto_syncs(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "proj"
            skills_root = project / "skills"
            src_skill = Path(tmp) / "incoming-skill"
            src_skill.mkdir(parents=True)
            (src_skill / "SKILL.md").write_text(
                "---\nname: uv-unwrapping\ndescription: Clean UV seams and texel density packing in Blender\n---\n\n"
                "# UV Unwrapping\n\nKeep texel density uniform.\n",
                encoding="utf-8",
            )

            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(["init", "--root", str(skills_root)]), 0)

            out = io.StringIO()
            with redirect_stdout(out):
                rc = main(
                    [
                        "add",
                        str(src_skill),
                        "--into",
                        "3d/blender",
                        "--root",
                        str(skills_root),
                        "--project",
                        str(project),
                        "--targets",
                        "agents,claude",
                    ]
                )
            self.assertEqual(rc, 0)
            installed = skills_root / "3d" / "blender" / "uv-unwrapping" / "SKILL.md"
            self.assertTrue(installed.is_file())
            agents_text = (project / "AGENTS.md").read_text(encoding="utf-8")
            self.assertIn("3d/blender/uv-unwrapping", agents_text)
            self.assertIn("Whenever a new skill is installed", agents_text)
            self.assertIn("Router size:", out.getvalue())


if __name__ == "__main__":
    unittest.main()
