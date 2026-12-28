"""Command-line interface for ArborFlow."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from arborflow import __version__
from arborflow.adapters import build_adapter
from arborflow.compiler import compute_token_report, sync_targets
from arborflow.graph import render_ascii_tree, render_flow_mermaid
from arborflow.installer import add_skill
from arborflow.linter import lint_tree
from arborflow.runtime import FlowRunner
from arborflow.tree import scan_skill_tree


def _parse_kv_inputs(pairs: Optional[List[str]]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for pair in pairs or []:
        if "=" not in pair:
            raise ValueError(f"Invalid --input '{pair}'. Expected key=value.")
        key, raw = pair.split("=", 1)
        key = key.strip()
        # Try JSON parsing for numbers/booleans/lists, fallback to raw string
        try:
            out[key] = json.loads(raw)
        except json.JSONDecodeError:
            out[key] = raw
    return out


def cmd_init(args: argparse.Namespace) -> int:
    root = _resolve_skills_root(args)
    always_dir = root / "always-on"
    demo_dir = root / "demo"
    step1_dir = demo_dir / "1.plan"
    step2_dir = demo_dir / "2.implement"

    for d in (always_dir, step1_dir, step2_dir):
        d.mkdir(parents=True, exist_ok=True)

    always_file = always_dir / "core-rules.md"
    if not always_file.exists():
        always_file.write_text(
            "# Core Permanent Rules\n\n"
            "- Keep outputs concise, accurate, and directly actionable.\n"
            "- Never invent file paths or APIs that were not verified.\n"
            "- Whenever a new skill is installed or created, place it under `skills/<domain>/` "
            "via `arborflow add` (or manually) and run `arborflow check && arborflow sync` to keep the router optimized.\n",
            encoding="utf-8",
        )

    s1 = step1_dir / "SKILL.md"
    if not s1.exists():
        s1.write_text(
            "---\nname: plan\ndescription: Break down a task into clear implementation steps\n---\n\n"
            "# Plan Skill\n\nProduce a concise numbered plan with acceptance criteria.\n",
            encoding="utf-8",
        )

    s2 = step2_dir / "SKILL.md"
    if not s2.exists():
        s2.write_text(
            "---\nname: implement\ndescription: Implement the approved plan cleanly with tests\n---\n\n"
            "# Implement Skill\n\nExecute the plan step by step and verify results.\n",
            encoding="utf-8",
        )

    flow_file = demo_dir / "pipeline.flow"
    if not flow_file.exists():
        flow_file.write_text(
            "# Starter ArborFlow pipeline (0-token control flow)\n"
            'task = input("task", "Build a CLI helper")\n'
            'plan = call("demo/1.plan", task=task, tier="pro")\n'
            'if gate("Approve the plan and proceed to implementation?"):\n'
            '    result = call("demo/2.implement", plan=plan, tier="balanced")\n'
            '    log("Pipeline completed!")\n',
            encoding="utf-8",
        )

    print(f"Initialized ArborFlow skill tree at: {root}")
    print("Next steps:")
    print(f"  arborflow check --root {root}")
    print(f"  arborflow sync --root {root}")
    print(f"  arborflow run {flow_file} --root {root} --adapter mock --auto-approve")
    return 0


def _resolve_allowed_roots(args: argparse.Namespace, root: Path) -> List[Path]:
    extra = [Path(r).resolve() for r in (getattr(args, "allow_root", None) or [])]
    return [root, *extra]


def cmd_stats(args: argparse.Namespace) -> int:
    root = _resolve_skills_root(args)
    project_root = Path(args.project).resolve() if args.project else root.parent
    tree = scan_skill_tree(root, allowed_roots=_resolve_allowed_roots(args, root))
    report = compute_token_report(
        tree,
        project_root,
        router_mode=args.router_mode,
        router_budget=args.router_budget,
    )

    print("ArborFlow Token Budget Report")
    print("=" * 42)
    print(f"Skills root       : {root}")
    print(f"Router mode       : {args.router_mode}" + (f" (budget: {args.router_budget:,} tokens)" if args.router_budget else ""))
    print(f"Discovered        : {report.skill_count} skill(s), {report.flow_count} workflow(s), {report.rule_count} rule(s)")
    print(f"Flat context cost : ~{report.flat_tokens:,} tokens (if loaded all at once)")
    print(f"ArborFlow router  : ~{report.router_tokens:,} tokens (compact tree + always-on)")
    print(f"Context saved     : ~{report.saved_tokens:,} tokens (-{report.saved_percent:.1f}%)")
    return 0


def cmd_sync(args: argparse.Namespace) -> int:
    root = _resolve_skills_root(args)
    project_root = Path(args.project).resolve() if args.project else root.parent
    tree = scan_skill_tree(root, allowed_roots=_resolve_allowed_roots(args, root))
    targets = [t.strip() for t in args.targets.split(",") if t.strip()]
    written = sync_targets(
        tree,
        project_root,
        targets=targets,
        router_mode=args.router_mode,
        router_budget=args.router_budget,
    )
    report = compute_token_report(
        tree,
        project_root,
        router_mode=args.router_mode,
        router_budget=args.router_budget,
    )

    for path in written:
        print(f"Synced: {path}")
    print(
        f"Router size: ~{report.router_tokens:,} tokens vs ~{report.flat_tokens:,} flat "
        f"(-{report.saved_percent:.1f}% context saved, mode={args.router_mode})"
    )
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    root = _resolve_skills_root(args)
    tree = scan_skill_tree(root, allowed_roots=_resolve_allowed_roots(args, root))
    issues = lint_tree(tree, max_depth=args.max_depth)

    errors = [i for i in issues if i.severity == "error"]
    warnings = [i for i in issues if i.severity == "warning"]
    infos = [i for i in issues if i.severity == "info"]

    for issue in issues:
        print(issue.format(base=root))

    print(
        f"\nChecked {len(tree.skills)} skill(s) and {len(tree.flows)} workflow(s): "
        f"{len(errors)} error(s), {len(warnings)} warning(s), {len(infos)} info(s)."
    )
    return 1 if errors else 0


def cmd_graph(args: argparse.Namespace) -> int:
    root = _resolve_skills_root(args)
    tree = scan_skill_tree(root, allowed_roots=_resolve_allowed_roots(args, root))
    if args.flow:
        print(render_flow_mermaid(Path(args.flow).resolve()))
    elif args.format == "mermaid":
        # Render first flow or tree summary
        if tree.flows:
            first_flow = next(iter(tree.flows.values())).path
            print(render_flow_mermaid(first_flow))
        else:
            print("No .flow files found to render as Mermaid.", file=sys.stderr)
            return 1
    else:
        print(render_ascii_tree(tree))
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    flow_path = Path(args.flow).resolve()
    if not flow_path.is_file():
        print(f"Error: flow file not found: {flow_path}", file=sys.stderr)
        return 1

    if getattr(args, "global_scope", False):
        root = _resolve_skills_root(args)
    else:
        root = Path(args.root).resolve() if args.root else _infer_skills_root(flow_path)
    tree = scan_skill_tree(root, allowed_roots=_resolve_allowed_roots(args, root))
    inputs = _parse_kv_inputs(args.input)

    mock_script = None
    if args.mock_script:
        mock_script = json.loads(Path(args.mock_script).read_text(encoding="utf-8"))

    adapter = build_adapter(
        args.adapter,
        custom_cmd=args.cmd,
        mock_script=mock_script,
        timeout=args.timeout,
        json_usage=args.json_usage,
    )

    parallel_policy = "allow" if args.allow_concurrent_writes else args.parallel_policy
    runner = FlowRunner(
        tree=tree,
        adapter=adapter,
        inputs=inputs,
        auto_approve=args.auto_approve,
        allow_shell=args.allow_shell,
        max_calls=None if args.max_calls == 0 else args.max_calls,
        max_tokens=None if args.max_tokens == 0 else args.max_tokens,
        continuous=args.continuous,
        run_id=args.resume or args.run_id,
        resume=bool(args.resume),
        allow_stale_resume=args.allow_stale_resume,
        parallel_policy=parallel_policy,
        verbose=not args.quiet,
    )
    report = runner.run(flow_path)

    if report.adapter == "dry-run":
        mode_label = "SIMULATION (dry-run — no real CLIs, shell(), or checkpoints)"
    elif report.simulated:
        mode_label = "SIMULATION (mock)"
    else:
        mode_label = "LIVE EXECUTION"

    print("\nArborFlow Run Summary")
    print("=" * 42)
    print(f"Mode              : {mode_label}")
    print(f"Run ID            : {report.run_id}")
    print(f"Adapter           : {report.adapter}")
    print(f"0-token flow ops  : {report.control_ops}")
    print(f"Agent calls       : {report.agent_calls} (cached replays: {report.cached_replays})")
    print(f"Tokens (in / out) : {report.tokens_in:,} / {report.tokens_out:,} ({report.usage_source})")
    if report.thinking_tokens:
        print(f"Thinking tokens   : {report.thinking_tokens:,}")
    if report.cache_read_tokens or report.cache_write_tokens:
        print(f"Cache (read/write): {report.cache_read_tokens:,} / {report.cache_write_tokens:,}")
    if report.state_file:
        print(f"Checkpoint file   : {report.state_file}")
    return 0


def _infer_skills_root(flow_path: Path) -> Path:
    for parent in flow_path.parents:
        if parent.name in {"skills", ".skills"}:
            return parent
    return flow_path.parent


def _resolve_skills_root(args: argparse.Namespace) -> Path:
    if getattr(args, "global_scope", False):
        return (Path.home() / ".arborflow" / "skills").resolve()
    return Path(args.root).resolve()


def cmd_add(args: argparse.Namespace) -> int:
    root = _resolve_skills_root(args)
    project_root = Path(args.project).resolve() if args.project else root.parent
    targets = [t.strip() for t in args.targets.split(",") if t.strip()]
    res = add_skill(
        source=args.source,
        skills_root=root,
        into=args.into,
        name=args.name,
        project_root=project_root,
        targets=targets,
        do_sync=not args.no_sync,
        force=args.force,
        router_mode=args.router_mode,
        router_budget=args.router_budget,
    )

    print(f"Installed skill '{res.skill_name}' -> {res.installed_path}")
    errors = [i for i in res.issues if i.severity == "error"]
    warnings = [i for i in res.issues if i.severity == "warning"]
    for issue in errors + warnings:
        print(issue.format(base=root))
    for path in res.synced_files:
        print(f"Synced: {path}")
    print(
        f"Router size: ~{res.token_report.router_tokens:,} tokens vs ~{res.token_report.flat_tokens:,} flat "
        f"(-{res.token_report.saved_percent:.1f}% context saved, mode={args.router_mode})"
    )
    return 1 if errors else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="arborflow",
        description="Hierarchical skill trees + AST-sandboxed .flow workflow runtime (DSL sandbox, not OS isolation).",
    )
    parser.add_argument("--version", action="version", version=f"arborflow {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Scaffold a starter ArborFlow skill tree")
    p_init.add_argument("--root", default="skills", help="Skills root directory (default: skills)")
    p_init.add_argument("-g", "--global", dest="global_scope", action="store_true", help="Use global ~/.arborflow/skills for all projects")
    p_init.set_defaults(func=cmd_init)

    p_add = sub.add_parser("add", help="Install a local or GitHub skill into a branch, lint it, and auto-sync routers")
    p_add.add_argument("source", help="Local skill folder/SKILL.md path or GitHub repository URL")
    p_add.add_argument("--into", default="", help="Target branch inside skills root (e.g. 3d/blender or backend/api)")
    p_add.add_argument("--name", default=None, help="Override installed skill folder name")
    p_add.add_argument("--root", default="skills", help="Skills root directory")
    p_add.add_argument("-g", "--global", dest="global_scope", action="store_true", help="Install into global ~/.arborflow/skills")
    p_add.add_argument("--project", default=None, help="Project root directory")
    p_add.add_argument("--targets", default="agents,claude,cursor", help="Comma-separated sync targets")
    p_add.add_argument("--router-mode", choices=["full", "branches", "hybrid"], default="full", help="Router density: full, branches, or hybrid (default: full)")
    p_add.add_argument("--router-budget", type=int, default=None, help="Optional adaptive token budget for compiled router (always-on rules are preserved)")
    p_add.add_argument("--no-sync", action="store_true", help="Skip automatic router sync")
    p_add.add_argument("--force", action="store_true", help="Replace an existing installed skill directory safely via staged backup")
    p_add.set_defaults(func=cmd_add)

    p_stats = sub.add_parser("stats", help="Show context token savings (flat vs ArborFlow tree)")
    p_stats.add_argument("--root", default="skills", help="Skills root directory")
    p_stats.add_argument("-g", "--global", dest="global_scope", action="store_true", help="Inspect global ~/.arborflow/skills")
    p_stats.add_argument("--project", default=None, help="Project root directory")
    p_stats.add_argument("--router-mode", choices=["full", "branches", "hybrid"], default="full", help="Router density: full, branches, or hybrid (default: full)")
    p_stats.add_argument("--router-budget", type=int, default=None, help="Optional adaptive token budget for compiled router (always-on rules are preserved)")
    p_stats.add_argument("--allow-root", action="append", default=None, help="Additional explicitly authorized root directory (repeatable)")
    p_stats.set_defaults(func=cmd_stats)

    p_sync = sub.add_parser("sync", help="Compile & sync compact routing index to AGENTS.md / CLAUDE.md / Cursor")
    p_sync.add_argument("--root", default="skills", help="Skills root directory")
    p_sync.add_argument("-g", "--global", dest="global_scope", action="store_true", help="Sync global ~/.arborflow/skills")
    p_sync.add_argument("--project", default=None, help="Project root directory")
    p_sync.add_argument("--targets", default="agents,claude,cursor", help="Comma-separated targets: agents,claude,cursor")
    p_sync.add_argument("--router-mode", choices=["full", "branches", "hybrid"], default="full", help="Router density: full, branches, or hybrid (default: full)")
    p_sync.add_argument("--router-budget", type=int, default=None, help="Optional adaptive token budget for compiled router (always-on rules are preserved)")
    p_sync.add_argument("--allow-root", action="append", default=None, help="Additional explicitly authorized root directory (repeatable)")
    p_sync.set_defaults(func=cmd_sync)

    p_check = sub.add_parser("check", help="Statically validate skills and .flow workflows")
    p_check.add_argument("--root", default="skills", help="Skills root directory")
    p_check.add_argument("-g", "--global", dest="global_scope", action="store_true", help="Check global ~/.arborflow/skills")
    p_check.add_argument("--max-depth", type=int, default=4, help="Recommended max skill folder depth")
    p_check.add_argument("--allow-root", action="append", default=None, help="Additional explicitly authorized root directory (repeatable)")
    p_check.set_defaults(func=cmd_check)

    p_graph = sub.add_parser("graph", help="Render ASCII skill tree or Mermaid workflow graph")
    p_graph.add_argument("--root", default="skills", help="Skills root directory")
    p_graph.add_argument("-g", "--global", dest="global_scope", action="store_true", help="Graph global ~/.arborflow/skills")
    p_graph.add_argument("--flow", default=None, help="Path to a specific .flow file for Mermaid graph")
    p_graph.add_argument("--format", choices=["ascii", "mermaid"], default="ascii")
    p_graph.add_argument("--allow-root", action="append", default=None, help="Additional explicitly authorized root directory (repeatable)")
    p_graph.set_defaults(func=cmd_graph)

    p_run = sub.add_parser("run", help="Execute a .flow workflow with 0-token control flow")
    p_run.add_argument("flow", help="Path to .flow file")
    p_run.add_argument("--root", default=None, help="Skills root directory (auto-detected if omitted)")
    p_run.add_argument("-g", "--global", dest="global_scope", action="store_true", help="Resolve skills against global ~/.arborflow/skills")
    p_run.add_argument("--allow-root", action="append", default=None, help="Additional explicitly authorized root directory (repeatable)")
    p_run.add_argument(
        "--adapter",
        choices=["mock", "dry-run", "claude", "codex", "gemini", "custom"],
        default="mock",
        help="Default agent CLI adapter (default: mock)",
    )
    p_run.add_argument("--cmd", default=None, help="Custom shell command for --adapter custom")
    p_run.add_argument("--mock-script", default=None, help="JSON file of scripted mock responses")
    p_run.add_argument("--input", action="append", help="Workflow input as key=value (repeatable)")
    p_run.add_argument("--auto-approve", action="store_true", help="Auto-approve human gate() prompts")
    p_run.add_argument("--allow-shell", action="store_true", help="Enable shell() calls inside .flow")
    p_run.add_argument("--max-calls", type=int, default=25, help="Max LLM calls per run (default: 25, 0=unlimited)")
    p_run.add_argument("--max-tokens", type=int, default=0, help="Optional max total tokens per run (default: 0=unlimited)")
    p_run.add_argument("--continuous", action="store_true", help="Explicitly disable loop/call/token caps for continuous improvement loops")
    p_run.add_argument("--json-usage", action="store_true", help="Request JSON output from claude/codex CLIs to record exact API token & cache usage")
    p_run.add_argument("--run-id", default=None, help="Custom run ID for checkpointing")
    p_run.add_argument("--resume", default=None, help="Resume an existing run ID from checkpoint (0-token replay)")
    p_run.add_argument("--allow-stale-resume", action="store_true", help="Allow resuming even if .flow hash changed (modified steps still invalidate)")
    p_run.add_argument(
        "--parallel-policy",
        choices=["serialize", "fail", "allow"],
        default="serialize",
        help="Policy for concurrent live call() steps sharing a working directory (default: serialize)",
    )
    p_run.add_argument(
        "--allow-concurrent-writes",
        action="store_true",
        help="Shortcut for --parallel-policy allow (permit concurrent live call() steps in same cwd)",
    )
    p_run.add_argument("--timeout", type=int, default=300, help="Per-call CLI timeout in seconds")
    p_run.add_argument("--quiet", action="store_true", help="Suppress step-by-step logs")
    p_run.set_defaults(func=cmd_run)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
