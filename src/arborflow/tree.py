"""Skill tree discovery, rule inheritance, and token budget estimation."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple


ALWAYS_ON_DIRS = {"always-on", "always_on", "permanent", "regles-permanentes"}
ALWAYS_FILE_NAMES = {"_always.md", "always.md"}
SKILL_FILE_NAMES = {"SKILL.md", "skill.md"}


def estimate_tokens(text: str) -> int:
    """Fast, deterministic token estimate (~4 chars per token for mixed prose/code)."""
    if not text:
        return 0
    return max(1, math.ceil(len(text) / 4))


def parse_frontmatter(text: str) -> Tuple[Dict[str, str], str]:
    """Parse minimal YAML frontmatter without external dependencies."""
    if not text.startswith("---"):
        return {}, text
    lines = text.splitlines()
    end_idx = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end_idx = i
            break
    if end_idx is None:
        return {}, text

    meta: Dict[str, str] = {}
    for line in lines[1:end_idx]:
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            meta[key] = value
    body = "\n".join(lines[end_idx + 1 :]).lstrip("\n")
    return meta, body


def extract_first_summary(text: str) -> str:
    """Fallback summary from first heading or paragraph if frontmatter description is absent."""
    meta, body = parse_frontmatter(text)
    if meta.get("description"):
        return meta["description"]
    for line in body.splitlines():
        clean = line.strip()
        if not clean:
            continue
        if clean.startswith("#"):
            clean = clean.lstrip("#").strip()
        if clean:
            return clean[:120]
    return "No description"


@dataclass
class SkillNode:
    skill_id: str
    name: str
    description: str
    path: Path
    tokens: int
    depth: int
    inherited_rules: List[Path] = field(default_factory=list)


@dataclass
class FlowNode:
    flow_id: str
    path: Path
    description: str
    tokens: int
    depth: int


@dataclass
class RuleNode:
    rule_id: str
    path: Path
    scope: str  # "global" or relative directory scope
    tokens: int


@dataclass
class SkillTree:
    root: Path
    skills: Dict[str, SkillNode] = field(default_factory=dict)
    flows: Dict[str, FlowNode] = field(default_factory=dict)
    rules: List[RuleNode] = field(default_factory=list)

    def resolve_skill(self, ref: str, relative_to: Optional[Path] = None) -> Optional[Path]:
        """Resolve a skill or markdown rule reference by ID or relative path."""
        cleaned = ref.strip().replace("\\", "/")

        # 1. Exact ID match in discovered skills
        if cleaned in self.skills:
            return self.skills[cleaned].path

        # 2. Match without trailing /SKILL.md
        if cleaned.endswith("/SKILL.md"):
            trimmed = cleaned[: -len("/SKILL.md")]
            if trimmed in self.skills:
                return self.skills[trimmed].path

        # 3. Relative to calling flow directory
        candidates: List[Path] = []
        if relative_to is not None:
            base_dir = relative_to if relative_to.is_dir() else relative_to.parent
            candidates.append((base_dir / cleaned).resolve())
            candidates.append((base_dir / cleaned / "SKILL.md").resolve())

        # 4. Relative to skills root
        candidates.append((self.root / cleaned).resolve())
        candidates.append((self.root / cleaned / "SKILL.md").resolve())

        for cand in candidates:
            if cand.is_file():
                return cand

        # 5. Fallback suffix match (e.g. "1.modeling" if unique)
        matches = [
            node.path
            for sid, node in self.skills.items()
            if sid == cleaned or sid.endswith("/" + cleaned) or node.name == cleaned
        ]
        if len(matches) == 1:
            return matches[0]
        return None

    def get_inherited_rules(self, target_path: Path) -> List[Path]:
        """Collect global always-on rules + ancestor _always.md rules from root to target."""
        resolved_root = self.root.resolve()
        resolved_target = target_path.resolve()
        collected: List[Path] = []

        # 1. Global always-on directory rules
        for rule in self.rules:
            if rule.scope == "global":
                collected.append(rule.path)

        # 2. Walk from root down to target's directory collecting _always.md
        try:
            rel_parts = resolved_target.parent.relative_to(resolved_root).parts
        except ValueError:
            return collected

        current = resolved_root
        for part in ("",) + rel_parts:
            if part:
                current = current / part
            for fname in ALWAYS_FILE_NAMES:
                candidate = current / fname
                if candidate.is_file() and candidate.resolve() not in [p.resolve() for p in collected]:
                    collected.append(candidate)

        return collected

    def total_skill_tokens(self) -> int:
        return sum(s.tokens for s in self.skills.values())

    def total_global_rule_tokens(self) -> int:
        return sum(r.tokens for r in self.rules if r.scope == "global")


def scan_skill_tree(root: Path) -> SkillTree:
    """Recursively scan a skills root directory for rules, skills, and .flow workflows."""
    root = root.resolve()
    tree = SkillTree(root=root)
    if not root.exists():
        return tree

    # First pass: collect global always-on rules and scoped _always.md rules
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if any(part.startswith(".") for part in path.relative_to(root).parts):
            continue
        rel = path.relative_to(root)
        parts = rel.parts

        if len(parts) >= 2 and parts[0].lower() in ALWAYS_ON_DIRS and path.suffix.lower() == ".md":
            content = path.read_text(encoding="utf-8")
            tree.rules.append(
                RuleNode(
                    rule_id=rel.as_posix(),
                    path=path,
                    scope="global",
                    tokens=estimate_tokens(content),
                )
            )
        elif path.name in ALWAYS_FILE_NAMES:
            content = path.read_text(encoding="utf-8")
            scope = rel.parent.as_posix() if rel.parent != Path(".") else "global"
            tree.rules.append(
                RuleNode(
                    rule_id=rel.as_posix(),
                    path=path,
                    scope=scope,
                    tokens=estimate_tokens(content),
                )
            )

    # Second pass: collect skills and .flow workflows
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if any(part.startswith(".") for part in rel.parts):
            continue

        if path.name in SKILL_FILE_NAMES:
            content = path.read_text(encoding="utf-8")
            meta, _ = parse_frontmatter(content)
            skill_id = rel.parent.as_posix() if rel.parent != Path(".") else path.stem
            name = meta.get("name") or rel.parent.name or path.stem
            desc = extract_first_summary(content)
            inherited = tree.get_inherited_rules(path)
            tree.skills[skill_id] = SkillNode(
                skill_id=skill_id,
                name=name,
                description=desc,
                path=path,
                tokens=estimate_tokens(content),
                depth=len(rel.parts) - 1,
                inherited_rules=inherited,
            )
        elif path.suffix == ".flow":
            content = path.read_text(encoding="utf-8")
            flow_id = rel.with_suffix("").as_posix()
            desc = _extract_flow_comment(content)
            tree.flows[flow_id] = FlowNode(
                flow_id=flow_id,
                path=path,
                description=desc,
                tokens=estimate_tokens(content),
                depth=len(rel.parts),
            )

    return tree


def _extract_flow_comment(source: str) -> str:
    for line in source.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            text = stripped.lstrip("#").strip()
            if text:
                return text[:120]
        elif stripped:
            break
    return "Executable workflow"


def slugify(text: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "-", text.strip().lower()).strip("-")
    return cleaned or "unnamed"
