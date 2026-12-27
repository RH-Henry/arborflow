"""Tests for static linter, tree scanner, multi-agent compiler, and graph renderer."""

import tempfile
import unittest
from pathlib import Path

from arborflow.compiler import compute_token_report, sync_targets
from arborflow.graph import render_ascii_tree, render_flow_mermaid
from arborflow.linter import lint_tree
from arborflow.tree import scan_skill_tree


EXAMPLE_SKILLS = Path(__file__).resolve().parent.parent / "examples" / "blender-pipeline" / "skills"
EXAMPLE_FLOW = EXAMPLE_SKILLS / "3d" / "blender" / "asset.flow"


class TestLinterAndCompiler(unittest.TestCase):
    def test_blender_example_has_zero_errors(self):
        tree = scan_skill_tree(EXAMPLE_SKILLS)
        self.assertEqual(len(tree.skills), 5)
        self.assertEqual(len(tree.flows), 1)
        self.assertEqual(len(tree.rules), 2)

        issues = lint_tree(tree)
        errors = [i for i in issues if i.severity == "error"]
        self.assertEqual(errors, [])

        # Verify rule inheritance on 1.modeling (global studio-rules.md + blender/_always.md)
        modeling = tree.skills["3d/blender/1.modeling"]
        self.assertEqual(len(modeling.inherited_rules), 2)

    def test_linter_catches_broken_skill_and_unbounded_loop(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "skills"
            root.mkdir()
            bad_flow = root / "broken.flow"
            bad_flow.write_text('while True:\n    call("does/not/exist")\n', encoding="utf-8")
            tree = scan_skill_tree(root)
            codes = {i.code for i in lint_tree(tree)}
            self.assertIn("AF101", codes)
            self.assertIn("AF102", codes)

    def test_sync_preserves_user_content_and_computes_savings(self):
        import shutil
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            skills_copy = project / "skills"
            shutil.copytree(EXAMPLE_SKILLS, skills_copy)
            tree = scan_skill_tree(skills_copy)
            agents_md = project / "AGENTS.md"
            agents_md.write_text("# My Custom Notes\n\nKeep this untouched.\n", encoding="utf-8")

            written = sync_targets(tree, project, targets=("agents", "claude", "cursor"))
            # 1 creative _brief.md (3d/blender) + 3 router targets
            self.assertEqual(len(written), 4)
            self.assertTrue((skills_copy / "3d" / "blender" / "_brief.md").is_file())

            content = agents_md.read_text(encoding="utf-8")
            self.assertIn("Keep this untouched.", content)
            self.assertIn("<!-- arborflow:start -->", content)
            self.assertIn("Always use metric units", content)
            self.assertIn("3d/blender/_brief.md", content)
            self.assertIn("3d/blender/asset.flow", content)
            self.assertIn("in parallel in a single tool turn", content)

            # Re-running sync should be idempotent
            sync_targets(tree, project, targets=("agents",))
            self.assertEqual(agents_md.read_text(encoding="utf-8").count("<!-- arborflow:start -->"), 1)

            report = compute_token_report(tree, project)
            self.assertGreater(report.flat_tokens, 0)
            self.assertGreater(report.router_tokens, 0)

    def test_branch_briefs_adapted_per_domain_and_respect_opt_out(self):
        import shutil
        studio_skills = Path(__file__).resolve().parent.parent / "examples" / "studio-workspace" / "skills"
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            skills_copy = project / "skills"
            shutil.copytree(studio_skills, skills_copy)
            tree = scan_skill_tree(skills_copy)

            sync_targets(tree, project, targets=("agents",))

            # Every multi-skill branch gets a _brief.md tailored to its domain mode
            blender_brief = (skills_copy / "3d" / "blender" / "_brief.md").read_text(encoding="utf-8")
            self.assertIn("Holistic Creative Direction", blender_brief)
            self.assertIn("Blender 4.2+", blender_brief)

            backend_brief = (skills_copy / "backend" / "api" / "_brief.md").read_text(encoding="utf-8")
            self.assertIn("Architecture & Contract Direction", backend_brief)
            self.assertIn("Pydantic v2", backend_brief)

            devops_brief = (skills_copy / "devops" / "deploy" / "_brief.md").read_text(encoding="utf-8")
            self.assertIn("Reliability & Safety Direction", devops_brief)

            # Explicit `mode: none` opts a branch out cleanly
            (skills_copy / "backend" / "api" / "_always.md").write_text(
                "---\nmode: none\n---\n# Opted out\n", encoding="utf-8"
            )
            (skills_copy / "backend" / "api" / "_brief.md").unlink()
            sync_targets(scan_skill_tree(skills_copy), project, targets=("agents",))
            self.assertFalse((skills_copy / "backend" / "api" / "_brief.md").exists())

    def test_graph_outputs_ascii_and_mermaid(self):
        tree = scan_skill_tree(EXAMPLE_SKILLS)
        ascii_out = render_ascii_tree(tree)
        self.assertIn("asset.flow", ascii_out)
        self.assertIn("1.modeling/", ascii_out)

        mermaid_out = render_flow_mermaid(EXAMPLE_FLOW)
        self.assertIn("flowchart TD", mermaid_out)
        self.assertIn("parallel fork", mermaid_out)
        self.assertIn("Gate:", mermaid_out)


if __name__ == "__main__":
    unittest.main()
