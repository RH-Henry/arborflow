"""Multi-agent router compiler (AGENTS.md, CLAUDE.md, .cursor/rules/arborflow.mdc) and token savings report."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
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
AUTO_BRIEF_MARKER = "<!-- arborflow:branch-brief"
VALID_ROUTER_MODES = ("full", "branches", "hybrid")

NORMATIVE_PATTERN = re.compile(
    r"\b(must|never|always|required|mandatory|forbidden|reject|fail|rfc\s*\d+|"
    r"security|auth|idempoten\w*|limit|verify|check|zero|0\s+n-gon|param\w*|hmac|replay)\b",
    re.IGNORECASE,
)
CONSTRAINT_HEADINGS = (
    "rules",
    "must",
    "requirements",
    "constraints",
    "security",
    "checklist",
    "invariants",
    "guardrails",
)
BULLET_RE = re.compile(r"^(?:[-*]|\d+[.)])\s+(.+)$")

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


def _clip_bullet(text: str, limit: int = 160) -> Tuple[str, bool]:
    cleaned = text.strip()
    if len(cleaned) > limit:
        return cleaned[:limit].rstrip(), True
    return cleaned, False


def _extract_key_bullets(skill_path: Path, max_bullets: int = 4) -> Tuple[List[str], bool]:
    """Extract explicit `must`/`key_rules` frontmatter items and highest-priority normative bullets."""
    meta, body = parse_frontmatter(skill_path.read_text(encoding="utf-8"))
    explicit_bullets: List[str] = []
    seen: set[str] = set()
    was_truncated = False

    for key in ("must", "key_rules"):
        raw = meta.get(key, "").strip()
        if not raw:
            continue
        for part in re.split(r"[|;]", raw):
            item = part.strip().lstrip("-* ").strip()
            if not item:
                continue
            clipped, did_clip = _clip_bullet(item, 160)
            if did_clip:
                was_truncated = True
            norm = clipped.lower()
            if norm not in seen:
                seen.add(norm)
                explicit_bullets.append(clipped)

    candidates: List[Tuple[int, int, str, bool]] = []
    in_constraint_section = False
    idx = 0
    for line in body.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            heading = stripped.lstrip("#").strip().lower()
            in_constraint_section = any(tok in heading for tok in CONSTRAINT_HEADINGS)
            continue
        m = BULLET_RE.match(stripped)
        if not m:
            continue
        clipped, did_clip = _clip_bullet(m.group(1), 160)
        if not clipped:
            continue
        if clipped.lower() in seen:
            continue
        seen.add(clipped.lower())
        is_normative = bool(NORMATIVE_PATTERN.search(clipped))
        if in_constraint_section and is_normative:
            priority = 2
        elif in_constraint_section or is_normative:
            priority = 1
        else:
            priority = 0
        candidates.append((priority, idx, clipped, did_clip))
        idx += 1

    remaining = max(0, max_bullets - len(explicit_bullets))
    if len(candidates) > remaining:
        was_truncated = True
        picked = sorted(candidates, key=lambda c: (-c[0], c[1]))[:remaining]
        picked.sort(key=lambda c: c[1])
    else:
        picked = candidates

    for _prio, _idx, _text, did_clip in picked:
        if did_clip:
            was_truncated = True

    selected = [*explicit_bullets, *(c[2] for c in picked)]
    return selected, was_truncated


def compile_branch_briefs(tree: SkillTree) -> List[Tuple[str, str, Path]]:
    """Compile a domain-adapted `_brief.md` for every multi-skill branch (preserving hand-authored files)."""
    branch_modes = detect_branch_modes(tree)
    written: List[Tuple[str, str, Path]] = []

    for bkey, (mode, skills) in sorted(branch_modes.items()):
        branch_dir = ensure_within_roots(tree.root / bkey, tree.allowed_roots, label="branch directory")
        brief_path = ensure_within_roots(branch_dir / BRIEF_FILENAME, tree.allowed_roots, label="branch brief")

        if brief_path.is_file():
            existing = brief_path.read_text(encoding="utf-8")
            if not existing.lstrip().startswith(AUTO_BRIEF_MARKER):
                # Preserve hand-authored branch briefs untouched.
                continue

        heading, direction_bullets = MODE_DIRECTIONS[mode]
        lines: List[str] = [
            f"{AUTO_BRIEF_MARKER} mode={mode} (auto-generated by `arborflow sync`; remove this comment to preserve manual edits) -->",
            f"# Branch Brief — `{bkey}` (`{mode}`)",
            "",
            "> **Pointer map only — not a complete substitute for full skills.** Read `_always.md` rules below in full, and open the relevant `SKILL.md` files (in parallel) when implementing detailed checklists.",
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
            bullets, was_truncated = _extract_key_bullets(resolved_skill, max_bullets=4)
            lines.append(f"### `{skill.skill_id}` — {skill.description}")
            for bullet in bullets:
                lines.append(f"- {bullet}")
            if was_truncated:
                lines.append(f"- *More details/constraints omitted — read `{skill.skill_id}/SKILL.md`.*")
            lines.append("")

        atomic_write_text(brief_path, "\n".join(lines).rstrip("\n") + "\n")
        written.append((bkey, mode, brief_path))

    return written


def build_router_markdown(
    tree: SkillTree,
    project_root: Path,
    inline_always: bool = True,
    router_mode: str = "full",
    router_budget: Optional[int] = None,
) -> str:
    """Build a minimal, high-signal routing table pointing into the skill tree.

    Modes:
      - ``full`` (default): always-on rules, branch briefs, `.flow` workflows, and all leaf skills.
      - ``branches``: always-on rules, branch briefs, `.flow` workflows, and only unbriefed standalone skills.
      - ``hybrid``: always-on rules, branch briefs, and `.flow` workflows only (leaves leaf skill indexing to native loaders).
    """
    mode = router_mode.strip().lower()
    if mode not in VALID_ROUTER_MODES:
        raise ValueError(f"Unknown router mode '{router_mode}'. Use {', '.join(VALID_ROUTER_MODES)}.")
    if router_budget is not None and router_budget < 0:
        raise ValueError("router_budget must be >= 0 (or None).")
    budget = None if router_budget in (None, 0) else router_budget

    try:
        rel_skills = tree.root.resolve().relative_to(project_root.resolve()).as_posix()
    except ValueError:
        rel_skills = tree.root.as_posix()

    branch_modes = detect_branch_modes(tree)
    briefed_skill_ids = {s.skill_id for _bmode, bskills in branch_modes.values() for s in bskills}
    global_rules = [r for r in tree.rules if r.scope == "global"]

    def _render_router(
        effective_mode: str,
        compact_skills: bool = False,
        compact_flows: bool = False,
        budget_note: Optional[str] = None,
    ) -> str:
        lines: List[str] = [
            START_MARKER,
            "## ArborFlow Skill Tree",
            "",
        ]
        if effective_mode == "hybrid":
            lines.append(
                f"Skills root: `{rel_skills}/` — **Hybrid mode:** native host skill discovery lists individual skills. "
                "Use the always-on rules, branch briefs, and workflows below."
            )
        else:
            lines.append(
                f"Skills root: `{rel_skills}/` — **Do not load all skills upfront.** "
                "Read only the branch `_brief.md` or `.flow` matching the user's task."
            )
        lines.append("")

        # Permanent rules section — NEVER dropped during budget compaction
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
            for bkey, (bmode, bskills) in sorted(branch_modes.items()):
                lines.append(f"- `{rel_skills}/{bkey}/{BRIEF_FILENAME}` (`{bmode}`, {len(bskills)} skills)")
            lines.append("")

        # Executable workflows section
        if tree.flows:
            lines.append("### Executable 0-Token Workflows (`.flow`)")
            for fid, flow in sorted(tree.flows.items()):
                if compact_flows:
                    lines.append(f"- `{rel_skills}/{fid}.flow`")
                else:
                    lines.append(f"- `{rel_skills}/{fid}.flow` — {flow.description}")
            lines.append("")

        if effective_mode == "full" and tree.skills:
            lines.append("### Skill Branches")
            branches: Dict[str, List[str]] = {}
            for sid, skill in sorted(tree.skills.items()):
                parts = sid.split("/")
                branch = parts[0] if len(parts) > 1 else "(root)"
                entry = f"`{sid}`" if compact_skills else f"`{sid}` ({skill.description[:72]})"
                branches.setdefault(branch, []).append(entry)

            for branch, items in sorted(branches.items()):
                lines.append(f"- **{branch}/**")
                for item in items:
                    lines.append(f"  - {item}")
            lines.append("")
        elif effective_mode == "branches" and tree.skills:
            standalone = [
                (sid, skill) for sid, skill in sorted(tree.skills.items()) if sid not in briefed_skill_ids
            ]
            if standalone:
                lines.append("### Standalone Skills")
                for sid, skill in standalone:
                    entry = f"`{sid}`" if compact_skills else f"`{sid}` ({skill.description[:72]})"
                    lines.append(f"- {entry}")
                lines.append("")

        if effective_mode == "hybrid":
            lines.append(
                "> **Hybrid mode:** Leaf `SKILL.md` listing is delegated to the host's native catalog to avoid double-indexing. "
                "Start with a branch's `_brief.md` for global direction and `_always.md` rules; if deeper `SKILL.md` files are needed, read them **in parallel in a single tool turn**. "
                "Follow `.flow` files as your step checklist during interactive sessions (do not spawn nested `arborflow run` subprocesses unless the user explicitly asks to execute the CLI runner)."
            )
        else:
            lines.append(
                "> Start with a branch's `_brief.md` for global direction; if deeper `SKILL.md` files are needed, read them **in parallel in a single tool turn**. "
                "Follow `.flow` files as your step checklist during interactive sessions (do not spawn nested `arborflow run` subprocesses unless the user explicitly asks to execute the CLI runner)."
            )
        if budget_note:
            lines.append(budget_note)
        lines.append(END_MARKER)
        return "\n".join(lines) + "\n"

    if mode == "full":
        candidates: List[Tuple[str, bool, bool, str]] = [
            ("full", False, False, ""),
            ("full", True, False, "mode=full->ids_only"),
            ("branches", True, False, "mode=full->branches"),
            ("hybrid", True, True, "mode=full->hybrid"),
        ]
    elif mode == "branches":
        candidates = [
            ("branches", False, False, ""),
            ("branches", True, False, "mode=branches->ids_only"),
            ("hybrid", True, True, "mode=branches->hybrid"),
        ]
    else:
        candidates = [
            ("hybrid", True, False, ""),
            ("hybrid", True, True, "mode=hybrid->compact_flows"),
        ]

    rendered = ""
    for idx, (eff_mode, c_skills, c_flows, reason) in enumerate(candidates):
        note = f"<!-- arborflow:budget-compacted target={budget} {reason} -->" if (budget is not None and idx > 0) else None
        rendered = _render_router(eff_mode, compact_skills=c_skills, compact_flows=c_flows, budget_note=note)
        if budget is None or estimate_tokens(rendered) <= budget:
            return rendered

    est = estimate_tokens(rendered)
    final_reason = candidates[-1][3] or f"mode={mode}"
    note = (
        f"<!-- arborflow:budget-compacted target={budget} actual={est} "
        f"{final_reason} always_on_preserved=true -->"
    )
    return _render_router(
        candidates[-1][0],
        compact_skills=candidates[-1][1],
        compact_flows=candidates[-1][2],
        budget_note=note,
    )


def compute_token_report(
    tree: SkillTree,
    project_root: Path,
    router_mode: str = "full",
    router_budget: Optional[int] = None,
) -> TokenReport:
    flat_tokens = tree.total_skill_tokens() + sum(r.tokens for r in tree.rules) + sum(
        f.tokens for f in tree.flows.values()
    )
    router_md = build_router_markdown(
        tree,
        project_root,
        inline_always=True,
        router_mode=router_mode,
        router_budget=router_budget,
    )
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
    router_mode: str = "full",
    router_budget: Optional[int] = None,
) -> List[Path]:
    """Write or update managed ArborFlow routing blocks and domain-adapted `_brief.md` digests."""
    resolved_project = project_root.resolve()
    written: List[Path] = []
    if compile_briefs:
        for _bkey, _mode, brief_path in compile_branch_briefs(tree):
            written.append(brief_path)

    block = build_router_markdown(
        tree,
        resolved_project,
        router_mode=router_mode,
        router_budget=router_budget,
    )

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
