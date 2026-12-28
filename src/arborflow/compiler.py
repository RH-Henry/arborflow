"""Multi-agent router compiler (AGENTS.md, CLAUDE.md, .cursor/rules/arborflow.mdc) and token savings report."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from arborflow.tree import (
    SkillNode,
    SkillTree,
    atomic_write_text,
    ensure_within_roots,
    estimate_tokens,
    parse_frontmatter,
)


START_MARKER = "<!-- arborflow:start -->"
END_MARKER = "<!-- arborflow:end -->"
BRIEF_FILENAME = "_brief.md"

MODE_KEYWORDS: Dict[str, set[str]] = {
    "creative": {
        "3d", "blender", "design", "ui", "ux", "art", "creative", "video",
        "audio", "music", "photo", "illustration", "branding", "canva",
        "animation", "vfx", "shader", "cinematography", "game-art",
    },
    "ops": {
        "devops", "cloud", "infra", "deploy", "docker", "k8s", "kubernetes",
        "ci", "cd", "sre", "terraform", "observability", "security",
    },
    "data": {
        "data", "sql", "analytics", "ml", "etl", "bi", "warehouse", "dbt",
    },
    "docs": {
        "docs", "writing", "content", "copy", "marketing", "rfc", "guides",
    },
}

MODE_DIRECTIONS: Dict[str, Tuple[str, List[str]]] = {
    "creative": (
        "Holistic Creative Direction (Read Before Executing)",
        [
            "**Do NOT work in blind sequential tunnel vision.** Lock the unified artistic vision first: composition, camera framing, lighting/mood, silhouette, and focal hierarchy.",
            "Treat the sub-skills below as interconnected facets of one cohesive piece, not isolated checkboxes.",
            "Open individual `SKILL.md` files (in parallel) only when you need detailed checklists.",
        ],
    ),
    "engineering": (
        "Architecture & Contract Direction (Read Before Coding)",
        [
            "**Align contracts upfront before editing files:** lock schemas, public interfaces, error formats, auth boundaries, and edge-case tests together so modules stay coherent.",
            "Avoid serial file-by-file rewrites; if you need full details from multiple `SKILL.md` files below, read them **in parallel in one tool turn**.",
        ],
    ),
    "ops": (
        "Reliability & Safety Direction (Read Before Mutating Infra)",
        [
            "**Verify blast radius and rollback first:** lock least-privilege permissions, idempotency, health checks, and observability before changing deployment or CI configs.",
            "Open individual `SKILL.md` files (in parallel) only for provider-specific checklists.",
        ],
    ),
    "data": (
        "Data Integrity & Schema Direction (Read Before Querying)",
        [
            "**Lock grain, keys, and validation upfront:** confirm primary/foreign keys, nullability, backward-compatible migrations, and idempotent transforms before writing SQL/ETL.",
            "Open individual `SKILL.md` files (in parallel) only when deeper checklists are needed.",
        ],
    ),
    "docs": (
        "Audience & Clarity Direction (Read Before Drafting)",
        [
            "**Lock audience, structure, and verifiable facts upfront:** verify commands/APIs against real files first and keep prose concise and scannable.",
            "Open individual `SKILL.md` files (in parallel) only for format-specific templates.",
        ],
    ),
}


@dataclass
class TokenReport:
    skill_count: int
    flow_count: int
    rule_count: int
    flat_tokens: int
    router_tokens: int
    saved_tokens: int
    saved_percent: float


def _branch_key_for_skill(skill_id: str) -> str:
    parts = skill_id.split("/")
    if len(parts) >= 3:
        return "/".join(parts[:2])
    if len(parts) == 2:
        return parts[0]
    return ""


def _read_branch_mode(branch_dir: Path, allowed_roots: Sequence[Path]) -> Optional[str]:
    """Check optional `mode: creative|engineering|ops|data|docs|none` in branch `_always.md` frontmatter."""
    for fname in ("_always.md", "always.md"):
        p = branch_dir / fname
        if p.is_symlink() or p.exists():
            resolved = ensure_within_roots(p, allowed_roots, label="branch rule")
            if resolved.is_file():
                meta, _ = parse_frontmatter(resolved.read_text(encoding="utf-8"))
                mode = meta.get("mode", "").strip().lower()
                if mode in MODE_DIRECTIONS or mode == "none":
                    return mode
    return None


def detect_branch_modes(tree: SkillTree) -> Dict[str, Tuple[str, List[SkillNode]]]:
    """Detect all multi-skill branches (>=2 skills) and classify each into an adapted brief mode."""
    grouped: Dict[str, List[SkillNode]] = {}
    for sid, skill in sorted(tree.skills.items()):
        bkey = _branch_key_for_skill(sid)
        if not bkey:
            continue
        grouped.setdefault(bkey, []).append(skill)

    result: Dict[str, Tuple[str, List[SkillNode]]] = {}
    for bkey, skills in grouped.items():
        if len(skills) < 2:
            continue
        branch_dir = tree.root / bkey
        explicit = _read_branch_mode(branch_dir, tree.allowed_roots)
        if explicit == "none":
            continue
        if explicit is not None:
            result[bkey] = (explicit, skills)
            continue

        segments = {seg.lower() for seg in bkey.split("/")}
        matched_mode = "engineering"
        for mode_name in ("creative", "ops", "data", "docs"):
            if segments & MODE_KEYWORDS[mode_name]:
                matched_mode = mode_name
                break
        result[bkey] = (matched_mode, skills)
    return result


def _extract_key_bullets(skill_path: Path, max_bullets: int = 3) -> List[str]:
    _, body = parse_frontmatter(skill_path.read_text(encoding="utf-8"))
    bullets: List[str] = []
    for line in body.splitlines():
        stripped = line.strip()
        if stripped.startswith(("- ", "* ")) or (len(stripped) > 3 and stripped[0].isdigit() and stripped[1:3] in {". ", ") "}):
            bullets.append(stripped.lstrip("-*0123456789.) ").strip()[:140])
            if len(bullets) >= max_bullets:
                break
    return bullets


def compile_branch_briefs(tree: SkillTree) -> List[Tuple[str, str, Path]]:
    """Compile a domain-adapted `_brief.md` for every multi-skill branch (unless `mode: none`)."""
    branch_modes = detect_branch_modes(tree)
    written: List[Tuple[str, str, Path]] = []

    for bkey, (mode, skills) in sorted(branch_modes.items()):
        branch_dir = ensure_within_roots(tree.root / bkey, tree.allowed_roots, label="branch directory")
        brief_path = ensure_within_roots(branch_dir / BRIEF_FILENAME, tree.allowed_roots, label="branch brief")
        heading, direction_bullets = MODE_DIRECTIONS[mode]
        lines: List[str] = [
            f"<!-- arborflow:branch-brief mode={mode} (auto-generated by `arborflow sync`) -->",
            f"# Branch Brief — `{bkey}` (`{mode}`)",
            "",
            f"## {heading}",
        ]
        for b in direction_bullets:
            lines.append(f"- {b}")
        lines.append("")

        # Inline branch _always.md rules so the agent gets rules + direction in 1 single read
        for fname in ("_always.md", "always.md"):
            rule_file = branch_dir / fname
            if rule_file.is_symlink() or rule_file.exists():
                resolved_rule = ensure_within_roots(rule_file, tree.allowed_roots, label="branch rule")
                if resolved_rule.is_file():
                    _, rbody = parse_frontmatter(resolved_rule.read_text(encoding="utf-8"))
                    lines.append("## Branch Rules (`_always.md`)")
                    lines.append(rbody.strip())
                    lines.append("")
                    break

        lines.append("## Branch Skills Overview")
        for skill in skills:
            resolved_skill = ensure_within_roots(skill.path, tree.allowed_roots, label="skill")
            lines.append(f"### `{skill.skill_id}` — {skill.description}")
            for bullet in _extract_key_bullets(resolved_skill, max_bullets=3):
                lines.append(f"- {bullet}")
            lines.append("")

        atomic_write_text(brief_path, "\n".join(lines).rstrip("\n") + "\n")
        written.append((bkey, mode, brief_path))

    return written


def build_router_markdown(tree: SkillTree, project_root: Path, inline_always: bool = True) -> str:
    """Build a minimal, high-signal routing table pointing into the skill tree."""
    try:
        rel_skills = tree.root.resolve().relative_to(project_root.resolve()).as_posix()
    except ValueError:
        rel_skills = tree.root.as_posix()

    branch_modes = detect_branch_modes(tree)

    lines: List[str] = [
        START_MARKER,
        "## ArborFlow Skill Tree",
        "",
        f"Skills root: `{rel_skills}/` — **Do not load all skills upfront.** Read only the branch `_brief.md` or `.flow` matching the user's task.",
        "",
    ]

    # Permanent rules section — inlined by default so agents NEVER forget to read them
    global_rules = [r for r in tree.rules if r.scope == "global"]
    if global_rules:
        lines.append("### Always-On Rules (Apply to Every Task)")
        for rule in global_rules:
            if inline_always and (rule.path.is_symlink() or rule.path.exists()):
                resolved_rule = ensure_within_roots(rule.path, tree.allowed_roots, label="global rule")
                if resolved_rule.is_file():
                    body = resolved_rule.read_text(encoding="utf-8").strip()
                    lines.append(f"<!-- source: {rel_skills}/{rule.rule_id} -->")
                    lines.append(body)
                    lines.append("")
            else:
                lines.append(f"- `{rel_skills}/{rule.rule_id}`")
        if not inline_always:
            lines.append("")

    # Domain-adapted branch briefs (1-read holistic direction + branch rules)
    if branch_modes:
        lines.append("### Branch Briefs (Read First for Global Direction)")
        for bkey, (mode, _skills) in sorted(branch_modes.items()):
            lines.append(f"- `{rel_skills}/{bkey}/{BRIEF_FILENAME}` (`{mode}`)")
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
        "> Start with a branch's `_brief.md` for global direction; if deeper `SKILL.md` files are needed, read them **in parallel in a single tool turn**. "
        "Follow `.flow` files as your step checklist during interactive sessions (do not spawn nested `arborflow run` subprocesses unless the user explicitly asks to execute the CLI runner)."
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


def _upsert_managed_block(
    target_file: Path,
    block: str,
    header: str = "",
    allowed_root: Optional[Path] = None,
) -> None:
    if allowed_root is not None:
        ensure_within_roots(target_file, (allowed_root,), label="sync target")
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
            atomic_write_text(target_file, updated.rstrip("\n") + "\n")
            return
        sep = "\n\n" if existing.strip() else ""
        atomic_write_text(target_file, existing.rstrip("\n") + sep + block)
    else:
        prefix = f"{header}\n\n" if header else ""
        atomic_write_text(target_file, prefix + block)


def sync_targets(
    tree: SkillTree,
    project_root: Path,
    targets: Sequence[str] = ("agents", "claude", "cursor"),
    compile_briefs: bool = True,
) -> List[Path]:
    """Write or update managed ArborFlow routing blocks and domain-adapted `_brief.md` digests."""
    resolved_project = project_root.resolve()
    written: List[Path] = []
    if compile_briefs:
        for _bkey, _mode, brief_path in compile_branch_briefs(tree):
            written.append(brief_path)

    block = build_router_markdown(tree, resolved_project)

    for target in targets:
        key = target.strip().lower()
        if key == "agents":
            out = resolved_project / "AGENTS.md"
            _upsert_managed_block(out, block, header="# AGENTS", allowed_root=resolved_project)
            written.append(out)
        elif key == "claude":
            out = resolved_project / "CLAUDE.md"
            _upsert_managed_block(out, block, header="# CLAUDE", allowed_root=resolved_project)
            written.append(out)
        elif key == "cursor":
            out = resolved_project / ".cursor" / "rules" / "arborflow.mdc"
            cursor_header = (
                "---\n"
                "description: ArborFlow skill tree router and workflow entrypoints\n"
                "alwaysApply: true\n"
                "---"
            )
            _upsert_managed_block(out, block, header=cursor_header, allowed_root=resolved_project)
            written.append(out)
        else:
            raise ValueError(f"Unknown sync target '{target}'. Use agents, claude, or cursor.")

    return written
