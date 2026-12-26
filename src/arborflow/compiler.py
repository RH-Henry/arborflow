"""Multi-agent router compiler (AGENTS.md, CLAUDE.md, .cursor/rules/arborflow.mdc) and token savings report."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Sequence

from arborflow.tree import SkillTree, estimate_tokens


START_MARKER = "<!-- arborflow:start -->"
END_MARKER = "<!-- arborflow:end -->"


@dataclass
class TokenReport:
    skill_count: int
    flow_count: int
    rule_count: int
    flat_tokens: int
    router_tokens: int
    saved_tokens: int
    saved_percent: float


def build_router_markdown(tree: SkillTree, project_root: Path, inline_always: bool = True) -> str:
    """Build a minimal, high-signal routing table pointing into the skill tree."""
    try:
        rel_skills = tree.root.resolve().relative_to(project_root.resolve()).as_posix()
    except ValueError:
        rel_skills = tree.root.as_posix()

    lines: List[str] = [
        START_MARKER,
        "## ArborFlow Skill Tree",
        "",
        f"Skills root: `{rel_skills}/` — **Do not load all skills upfront.** Read only the branch or `.flow` matching the user's task.",
        "",
    ]

    # Permanent rules section — inlined by default so agents NEVER forget to read them
    global_rules = [r for r in tree.rules if r.scope == "global"]
    if global_rules:
        lines.append("### Always-On Rules (Apply to Every Task)")
        for rule in global_rules:
            if inline_always and rule.path.is_file():
                body = rule.path.read_text(encoding="utf-8").strip()
                lines.append(f"<!-- source: {rel_skills}/{rule.rule_id} -->")
                lines.append(body)
                lines.append("")
            else:
                lines.append(f"- `{rel_skills}/{rule.rule_id}`")
        if not inline_always:
            lines.append("")

    # Executable workflows section
    if tree.flows:
        lines.append("### Executable 0-Token Workflows (`.flow`)")
        for fid, flow in sorted(tree.flows.items()):
            lines.append(f"- `{rel_skills}/{fid}.flow` — {flow.description}")
        lines.append("")

    # Compact branch index (grouped by top-level folder so AGENTS.md stays tiny even with 100+ skills)
    if tree.skills:
        lines.append("### Skill Branches")
        branches: Dict[str, List[str]] = {}
        for sid, skill in sorted(tree.skills.items()):
            parts = sid.split("/")
            branch = parts[0] if len(parts) > 1 else "(root)"
            branches.setdefault(branch, []).append(f"`{sid}` ({skill.description[:72]})")

        for branch, items in sorted(branches.items()):
            lines.append(f"- **{branch}/**")
            for item in items:
                lines.append(f"  - {item}")
        lines.append("")

    lines.append(
        "> Run workflows with zero-token control flow via `arborflow run <path.flow>` "
        "or read the target `SKILL.md` + ancestor `_always.md` directly."
    )
    lines.append(END_MARKER)
    return "\n".join(lines) + "\n"


def compute_token_report(tree: SkillTree, project_root: Path) -> TokenReport:
    flat_tokens = tree.total_skill_tokens() + sum(r.tokens for r in tree.rules) + sum(
        f.tokens for f in tree.flows.values()
    )
    router_md = build_router_markdown(tree, project_root, inline_always=True)
    router_tokens = estimate_tokens(router_md)
    saved = max(0, flat_tokens - router_tokens)
    pct = (saved / flat_tokens * 100.0) if flat_tokens > 0 else 0.0
    return TokenReport(
        skill_count=len(tree.skills),
        flow_count=len(tree.flows),
        rule_count=len(tree.rules),
        flat_tokens=flat_tokens,
        router_tokens=router_tokens,
        saved_tokens=saved,
        saved_percent=round(pct, 1),
    )


def _upsert_managed_block(target_file: Path, block: str, header: str = "") -> None:
    target_file.parent.mkdir(parents=True, exist_ok=True)
    if target_file.is_file():
        existing = target_file.read_text(encoding="utf-8")
        if START_MARKER in existing and END_MARKER in existing:
            before = existing.split(START_MARKER, 1)[0]
            after = existing.split(END_MARKER, 1)[1]
            updated = before.rstrip("\n")
            if updated:
                updated += "\n\n"
            updated += block.rstrip("\n") + after
            target_file.write_text(updated.rstrip("\n") + "\n", encoding="utf-8")
            return
        sep = "\n\n" if existing.strip() else ""
        target_file.write_text(existing.rstrip("\n") + sep + block, encoding="utf-8")
    else:
        prefix = f"{header}\n\n" if header else ""
        target_file.write_text(prefix + block, encoding="utf-8")


def sync_targets(
    tree: SkillTree,
    project_root: Path,
    targets: Sequence[str] = ("agents", "claude", "cursor"),
) -> List[Path]:
    """Write or update managed ArborFlow routing blocks in target agent files."""
    block = build_router_markdown(tree, project_root)
    written: List[Path] = []

    for target in targets:
        key = target.strip().lower()
        if key == "agents":
            out = project_root / "AGENTS.md"
            _upsert_managed_block(out, block, header="# AGENTS")
            written.append(out)
        elif key == "claude":
            out = project_root / "CLAUDE.md"
            _upsert_managed_block(out, block, header="# CLAUDE")
            written.append(out)
        elif key == "cursor":
            out = project_root / ".cursor" / "rules" / "arborflow.mdc"
            cursor_header = (
                "---\n"
                "description: ArborFlow skill tree router and workflow entrypoints\n"
                "alwaysApply: true\n"
                "---"
            )
            _upsert_managed_block(out, block, header=cursor_header)
            written.append(out)
        else:
            raise ValueError(f"Unknown sync target '{target}'. Use agents, claude, or cursor.")

    return written
