"""Tests for static linter, tree scanner, multi-agent compiler, and graph renderer."""

import contextlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path

from arborflow.cli import main as cli_main
from arborflow.compiler import build_router_markdown, compute_token_report, sync_targets
from arborflow.graph import render_ascii_tree, render_flow_mermaid
from arborflow.linter import lint_tree
from arborflow.tree import estimate_tokens, scan_skill_tree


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

    def test_hybrid_and_branches_router_modes_eliminate_double_index(self):
        studio_skills = Path(__file__).resolve().parent.parent / "examples" / "studio-workspace" / "skills"
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            skills_copy = project / "skills"
            shutil.copytree(studio_skills, skills_copy)
            # Add a standalone single-skill branch (not compiled into a _brief.md)
            solo = skills_copy / "misc" / "solo"
            solo.mkdir(parents=True)
            (solo / "SKILL.md").write_text(
                "---\nname: solo\ndescription: Standalone helper skill outside multi-skill branches\n---\n\n# Solo\n",
                encoding="utf-8",
            )
            tree = scan_skill_tree(skills_copy)

            full_md = build_router_markdown(tree, project, router_mode="full")
            branches_md = build_router_markdown(tree, project, router_mode="branches")
            hybrid_md = build_router_markdown(tree, project, router_mode="hybrid")

            # Full lists leaf skills under briefed branches
            self.assertIn("### Skill Branches", full_md)
            self.assertIn("`3d/blender/1.modeling`", full_md)
            self.assertIn("`misc/solo`", full_md)

            # Branches omits briefed leaf skills, keeps standalone skill and branch briefs with counts
            self.assertNotIn("### Skill Branches", branches_md)
            self.assertIn("### Standalone Skills", branches_md)
            self.assertIn("`misc/solo`", branches_md)
            self.assertNotIn("`3d/blender/1.modeling`", branches_md)
            self.assertIn("skills/3d/blender/_brief.md", branches_md)
            self.assertIn("5 skills)", branches_md)

            # Hybrid omits leaf skill listing completely (delegated to native catalog)
            self.assertNotIn("### Skill Branches", hybrid_md)
            self.assertNotIn("### Standalone Skills", hybrid_md)
            self.assertNotIn("`3d/blender/1.modeling`", hybrid_md)
            self.assertNotIn("`misc/solo`", hybrid_md)
            self.assertIn("**Hybrid mode:**", hybrid_md)
            self.assertIn("skills/3d/blender/_brief.md", hybrid_md)
            self.assertIn("asset.flow", hybrid_md)
            self.assertLess(estimate_tokens(hybrid_md), estimate_tokens(full_md))

            with self.assertRaises(ValueError):
                build_router_markdown(tree, project, router_mode="invalid")

    def test_adaptive_router_budget_compacts_gracefully(self):
        studio_skills = Path(__file__).resolve().parent.parent / "examples" / "studio-workspace" / "skills"
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            skills_copy = project / "skills"
            shutil.copytree(studio_skills, skills_copy)
            always_dir = skills_copy / "always-on"
            always_dir.mkdir(exist_ok=True)
            (always_dir / "sentinel.md").write_text(
                "# Sentinel Rule\n\n- ALWAYS_KEEP_THIS_GLOBAL_RULE.\n",
                encoding="utf-8",
            )
            tree = scan_skill_tree(skills_copy)

            full_md = build_router_markdown(tree, project, router_mode="full")
            # Build expected ids-only size to pick exact target budgets deterministically
            full_tok = estimate_tokens(full_md)
            # First step: slightly under full forces ids_only compaction
            tight_ids = build_router_markdown(tree, project, router_mode="full", router_budget=full_tok - 10)
            self.assertIn("mode=full->ids_only", tight_ids)
            self.assertIn("`3d/blender/1.modeling`", tight_ids)
            self.assertIn("ALWAYS_KEEP_THIS_GLOBAL_RULE", tight_ids)

            # Second step: tighter than ids_only forces branches (or hybrid) compaction
            ids_tok = estimate_tokens(tight_ids)
            tight_branch = build_router_markdown(tree, project, router_mode="full", router_budget=ids_tok - 20)
            self.assertTrue(
                ("mode=full->branches" in tight_branch) or ("mode=full->hybrid" in tight_branch),
                f"Expected branch or hybrid compaction, got:\n{tight_branch}",
            )
            self.assertNotIn("`3d/blender/1.modeling`", tight_branch)
            self.assertIn("ALWAYS_KEEP_THIS_GLOBAL_RULE", tight_branch)

            # Extreme budget still never drops always-on rules
            tiny_md = build_router_markdown(tree, project, router_mode="full", router_budget=10)
            self.assertIn("always_on_preserved=true", tiny_md)
            self.assertIn("ALWAYS_KEEP_THIS_GLOBAL_RULE", tiny_md)

    def test_brief_preserves_hand_authored_and_prioritizes_normative_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            branch = project / "skills" / "backend" / "api"
            (branch / "1.webhooks").mkdir(parents=True)
            (branch / "2.errors").mkdir(parents=True)

            (branch / "1.webhooks" / "SKILL.md").write_text(
                "---\n"
                "name: webhooks\n"
                "description: Handle inbound billing webhooks safely\n"
                "must: Validate HMAC-SHA256 signatures\n"
                "---\n\n"
                "# Webhooks\n\n"
                "## Background\n"
                "- Overview note one\n"
                "- Overview note two\n"
                "- Overview note three\n"
                "- Overview note four\n"
                "- Overview note five\n\n"
                "## Security Requirements\n"
                "- Reject stale timestamps for replay protection.\n"
                "- Return RFC 7807 problem+json responses on errors.\n",
                encoding="utf-8",
            )
            (branch / "2.errors" / "SKILL.md").write_text(
                "---\nname: errors\ndescription: Consistent API error mapping\n---\n\n# Errors\n\n- Map failures cleanly.\n",
                encoding="utf-8",
            )

            tree = scan_skill_tree(project / "skills")
            sync_targets(tree, project, targets=("agents",))

            brief_path = branch / "_brief.md"
            brief = brief_path.read_text(encoding="utf-8")
            self.assertIn("Pointer map only — not a complete substitute for full skills.", brief)
            self.assertIn("Validate HMAC-SHA256 signatures", brief)
            self.assertIn("replay protection", brief)
            self.assertIn("RFC 7807", brief)
            self.assertIn("More details/constraints omitted — read `backend/api/1.webhooks/SKILL.md`.", brief)

            # Removing the auto-generated marker preserves manual edits across syncs
            custom_brief = "# Hand-Authored Brief\n\nDo not overwrite my custom guidance.\n"
            brief_path.write_text(custom_brief, encoding="utf-8")
            sync_targets(scan_skill_tree(project / "skills"), project, targets=("agents",))
            self.assertEqual(brief_path.read_text(encoding="utf-8"), custom_brief)

    def test_cli_sync_and_stats_hybrid_mode(self):
        studio_skills = Path(__file__).resolve().parent.parent / "examples" / "studio-workspace" / "skills"
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            skills_copy = project / "skills"
            shutil.copytree(studio_skills, skills_copy)

            buf_full = io.StringIO()
            with contextlib.redirect_stdout(buf_full):
                rc = cli_main(["stats", "--root", str(skills_copy), "--project", str(project), "--router-mode", "full"])
            self.assertEqual(rc, 0)
            self.assertIn("Router mode       : full", buf_full.getvalue())

            buf_hybrid = io.StringIO()
            with contextlib.redirect_stdout(buf_hybrid):
                rc = cli_main([
                    "sync",
                    "--root", str(skills_copy),
                    "--project", str(project),
                    "--targets", "agents",
                    "--router-mode", "hybrid",
                    "--router-budget", "500",
                ])
            self.assertEqual(rc, 0)
            self.assertIn("Router size:", buf_hybrid.getvalue())
            self.assertIn("mode=hybrid", buf_hybrid.getvalue())
            agents_text = (project / "AGENTS.md").read_text(encoding="utf-8")
            self.assertIn("**Hybrid mode:**", agents_text)
            self.assertNotIn("`3d/blender/1.modeling`", agents_text)


if __name__ == "__main__":
    unittest.main()
