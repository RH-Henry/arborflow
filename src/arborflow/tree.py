"""Skill tree discovery, rule inheritance, and token budget estimation."""

from __future__ import annotations

import math
import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple


ALWAYS_ON_DIRS = {"always-on", "always_on", "permanent", "regles-permanentes"}
ALWAYS_FILE_NAMES = {"_always.md", "always.md"}
SKILL_FILE_NAMES = {"SKILL.md", "skill.md"}


class PathSecurityError(ValueError):
    """Raised when a path escapes or symlinks outside explicitly authorized roots."""


def atomic_write_text(target: Path, content: str) -> None:
    """Atomically write UTF-8 text to target using a sibling temp file, fsync, and os.replace."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.",
        suffix=".tmp",
        dir=str(target.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
    except Exception:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise


def _check_no_null_bytes(raw: str | Path, *, label: str = "path") -> None:
    if "\x00" in str(raw):
        raise PathSecurityError(f"Security error: {label} contains null byte.")


def _normalize_roots(allowed_roots: Sequence[Path]) -> Tuple[Path, ...]:
    resolved: List[Path] = []
    for root in allowed_roots:
        _check_no_null_bytes(root, label="allowed root")
        r = Path(root).resolve()
        if r not in resolved:
            resolved.append(r)
    return tuple(resolved)


def is_within_roots(path: Path, allowed_roots: Sequence[Path]) -> bool:
    """Return True if path (after resolving all symlinks) stays inside any allowed root."""
    if "\x00" in str(path):
        return False
    resolved = path.resolve(strict=False)
    for root in allowed_roots:
        root_resolved = Path(root).resolve(strict=False)
        if resolved == root_resolved or resolved.is_relative_to(root_resolved):
            return True
    return False


def ensure_within_roots(path: Path, allowed_roots: Sequence[Path], *, label: str = "path") -> Path:
    """Resolve path (following symlinks) and raise PathSecurityError if it leaves allowed_roots."""
    _check_no_null_bytes(path, label=label)
    if not allowed_roots:
        raise PathSecurityError(f"Security error: no allowed roots configured for {label} '{path}'.")
    resolved = path.resolve(strict=False)
    if not is_within_roots(resolved, allowed_roots):
        raise PathSecurityError(
            f"Security error: {label} '{path}' resolves to '{resolved}', outside allowed root(s)."
        )
    return resolved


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


def _is_windows_drive_path(text: str) -> bool:
    return bool(re.match(r"^[a-zA-Z]:", text))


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
    allowed_roots: Tuple[Path, ...] = field(default_factory=tuple)
    rejected_external_paths: List[Tuple[Path, Path]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.root = Path(self.root).resolve()
        if self.allowed_roots:
            roots = _normalize_roots(self.allowed_roots)
            if self.root not in roots:
                roots = (self.root, *roots)
            self.allowed_roots = roots
        else:
            self.allowed_roots = (self.root,)

    @staticmethod
    def _is_lexically_within_roots(path: Path, allowed_roots: Sequence[Path]) -> bool:
        norm = Path(os.path.normpath(str(path)))
        for root in allowed_roots:
            root_norm = Path(os.path.normpath(str(Path(root).resolve(strict=False))))
            if norm == root_norm or norm.is_relative_to(root_norm):
                return True
        return False

    def _collect_confined_candidates(
        self,
        cleaned: str,
        relative_to: Optional[Path],
        expand_fn,
        *,
        label: str,
    ) -> List[Path]:
        if not cleaned or "\x00" in cleaned:
            raise PathSecurityError(f"Security error: invalid empty or null-byte {label} reference.")

        if Path(cleaned).is_absolute() or cleaned.startswith("/") or _is_windows_drive_path(cleaned):
            abs_cand = Path(cleaned)
            ensure_within_roots(abs_cand, self.allowed_roots, label=label)
            candidates: List[Path] = []
            for cand in expand_fn(abs_cand):
                candidates.append(ensure_within_roots(cand, self.allowed_roots, label=label))
            return candidates

        base_dirs: List[Path] = []
        if relative_to is not None:
            resolved_rel = ensure_within_roots(relative_to, self.allowed_roots, label="relative base")
            base_dir = resolved_rel if resolved_rel.is_dir() else resolved_rel.parent
            base_raw = base_dir / cleaned
            root_raw = self.root / cleaned
            base_lex = self._is_lexically_within_roots(base_raw, self.allowed_roots)
            root_lex = self._is_lexically_within_roots(root_raw, self.allowed_roots)
            base_in = is_within_roots(base_raw, self.allowed_roots)
            root_in = is_within_roots(root_raw, self.allowed_roots)
            # If a path is lexically inside an allowed root yet resolves outside, it escaped via symlink!
            if (base_lex and not base_in) or (root_lex and not root_in):
                raise PathSecurityError(
                    f"Security error: {label} reference '{cleaned}' escapes allowed root(s) via symlink."
                )
            if not base_in and not root_in:
                raise PathSecurityError(
                    f"Security error: {label} reference '{cleaned}' resolves outside allowed root(s)."
                )
            if base_in:
                base_dirs.append(base_dir)
            if root_in and self.root not in base_dirs:
                base_dirs.append(self.root)
        else:
            if not is_within_roots(self.root / cleaned, self.allowed_roots):
                raise PathSecurityError(
                    f"Security error: {label} reference '{cleaned}' resolves outside allowed root(s)."
                )
            base_dirs.append(self.root)

        candidates = []
        for base in base_dirs:
            raw_target = base / cleaned
            for cand in expand_fn(raw_target):
                resolved_cand = ensure_within_roots(cand, self.allowed_roots, label=label)
                if resolved_cand not in candidates:
                    candidates.append(resolved_cand)
        return candidates

    def resolve_skill(self, ref: str, relative_to: Optional[Path] = None) -> Optional[Path]:
        """Resolve ONLY skill files (SKILL.md / skill.md) strictly within allowed_roots."""
        cleaned = ref.strip().replace("\\", "/")
        if not cleaned or "\x00" in cleaned:
            raise PathSecurityError("Security error: invalid empty or null-byte skill reference.")

        # 1. Exact ID match in discovered skills
        if cleaned in self.skills:
            return ensure_within_roots(self.skills[cleaned].path, self.allowed_roots, label="skill")

        # 2. Match without trailing /SKILL.md or /skill.md
        for fname in SKILL_FILE_NAMES:
            suffix = f"/{fname}"
            if cleaned.endswith(suffix):
                trimmed = cleaned[: -len(suffix)]
                if trimmed in self.skills:
                    return ensure_within_roots(self.skills[trimmed].path, self.allowed_roots, label="skill")

        # 3. Confined relative/absolute path checks (ONLY SKILL.md / skill.md)
        def _expand_skill(target: Path) -> List[Path]:
            return [target, target / "SKILL.md", target / "skill.md"]

        candidates = self._collect_confined_candidates(cleaned, relative_to, _expand_skill, label="skill")
        for cand in candidates:
            if cand.name in SKILL_FILE_NAMES and cand.is_file():
                return cand

        # 4. Fallback unique suffix match (only for simple non-traversal relative names)
        if (
            ".." not in cleaned.split("/")
            and not cleaned.startswith("/")
            and not Path(cleaned).is_absolute()
            and not _is_windows_drive_path(cleaned)
        ):
            matches = [
                ensure_within_roots(node.path, self.allowed_roots, label="skill")
                for sid, node in self.skills.items()
                if sid == cleaned or sid.endswith("/" + cleaned) or node.name == cleaned
            ]
            if len(matches) == 1:
                return matches[0]
        return None

    def resolve_rule(self, ref: str, relative_to: Optional[Path] = None) -> Optional[Path]:
        """Resolve ONLY markdown rule files (excluding SKILL.md) strictly within allowed_roots."""
        cleaned = ref.strip().replace("\\", "/")
        if not cleaned or "\x00" in cleaned:
            raise PathSecurityError("Security error: invalid empty or null-byte rule reference.")

        # 1. Exact rule_id match in discovered rules
        for rule in self.rules:
            if rule.rule_id == cleaned:
                return ensure_within_roots(rule.path, self.allowed_roots, label="rule")

        # 2. Confined path checks (.md only, never SKILL.md / skill.md)
        def _expand_rule(target: Path) -> List[Path]:
            out = [target]
            if target.suffix.lower() != ".md":
                out.append(target.with_name(target.name + ".md"))
            return out

        candidates = self._collect_confined_candidates(cleaned, relative_to, _expand_rule, label="rule")
        for cand in candidates:
            if cand.suffix.lower() == ".md" and cand.name not in SKILL_FILE_NAMES and cand.is_file():
                return cand
        return None

    def resolve_flow(self, ref: str, relative_to: Optional[Path] = None) -> Optional[Path]:
        """Resolve ONLY .flow workflow files strictly within allowed_roots."""
        cleaned = ref.strip().replace("\\", "/")
        if not cleaned or "\x00" in cleaned:
            raise PathSecurityError("Security error: invalid empty or null-byte flow reference.")

        # 1. Exact flow_id match in discovered flows
        trimmed = cleaned[:-5] if cleaned.endswith(".flow") else cleaned
        if trimmed in self.flows:
            return ensure_within_roots(self.flows[trimmed].path, self.allowed_roots, label="flow")

        # 2. Confined path checks (.flow only)
        def _expand_flow(target: Path) -> List[Path]:
            out = [target]
            if target.suffix != ".flow":
                out.append(target.with_name(target.name + ".flow"))
            return out

        candidates = self._collect_confined_candidates(cleaned, relative_to, _expand_flow, label="flow")
        for cand in candidates:
            if cand.suffix == ".flow" and cand.is_file():
                return cand
        return None

    def get_inherited_rules(self, target_path: Path, *, skip_external: bool = False) -> List[Path]:
        """Collect global always-on rules + ancestor _always.md rules from root to target."""
        resolved_root = self.root.resolve()
        resolved_target = ensure_within_roots(target_path, self.allowed_roots, label="skill target")
        collected: List[Path] = []
        seen: set[Path] = set()

        # 1. Global always-on directory rules
        for rule in self.rules:
            if rule.scope == "global":
                if not is_within_roots(rule.path, self.allowed_roots):
                    if skip_external:
                        continue
                    raise PathSecurityError(
                        f"Security error: rule '{rule.path}' resolves outside allowed root(s)."
                    )
                rpath = rule.path.resolve()
                if rpath not in seen:
                    seen.add(rpath)
                    collected.append(rpath)

        # 2. Walk from root down to target's directory collecting _always.md
        try:
            rel_parts = resolved_target.parent.relative_to(resolved_root).parts
        except ValueError:
            return collected

        current = resolved_root
        for part in ("",) + rel_parts:
            if part:
                current = current / part
            for fname in sorted(ALWAYS_FILE_NAMES):
                candidate = current / fname
                if candidate.is_symlink() or candidate.exists():
                    if not is_within_roots(candidate, self.allowed_roots):
                        if skip_external:
                            continue
                        raise PathSecurityError(
                            f"Security error: rule '{candidate}' resolves outside allowed root(s)."
                        )
                    cand_resolved = candidate.resolve()
                    if cand_resolved.is_file() and cand_resolved not in seen:
                        seen.add(cand_resolved)
                        collected.append(cand_resolved)

        return collected

    def total_skill_tokens(self) -> int:
        return sum(s.tokens for s in self.skills.values())

    def total_global_rule_tokens(self) -> int:
        return sum(r.tokens for r in self.rules if r.scope == "global")


def scan_skill_tree(root: Path, allowed_roots: Optional[Sequence[Path]] = None) -> SkillTree:
    """Recursively scan a skills root directory without following external symlinks."""
    root = Path(root).resolve()
    roots = _normalize_roots(allowed_roots) if allowed_roots else (root,)
    if root not in roots:
        roots = (root, *roots)
    tree = SkillTree(root=root, allowed_roots=roots)
    if not root.exists():
        return tree

    discovered_files: List[Path] = []
    seen_rejected: set[Tuple[Path, Path]] = set()

    def _record_rejected(entry: Path) -> None:
        resolved = entry.resolve(strict=False)
        pair = (entry, resolved)
        if pair not in seen_rejected:
            seen_rejected.add(pair)
            tree.rejected_external_paths.append(pair)

    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        cur_dir = Path(dirpath)
        kept_dirs: List[str] = []
        for dname in sorted(dirnames):
            if dname.startswith("."):
                continue
            dpath = cur_dir / dname
            if dpath.is_symlink():
                if not is_within_roots(dpath, tree.allowed_roots):
                    _record_rejected(dpath)
                # Never descend into symlinked directories (avoids cycles and external escape)
                continue
            kept_dirs.append(dname)
        dirnames[:] = kept_dirs

        for fname in sorted(filenames):
            if fname.startswith("."):
                continue
            fpath = cur_dir / fname
            if fpath.is_symlink() or not is_within_roots(fpath, tree.allowed_roots):
                if not is_within_roots(fpath, tree.allowed_roots):
                    _record_rejected(fpath)
                    continue
            if fpath.is_file():
                discovered_files.append(fpath)

    # First pass: collect global always-on rules and scoped _always.md rules
    for path in sorted(discovered_files):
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
    for path in sorted(discovered_files):
        rel = path.relative_to(root)

        if path.name in SKILL_FILE_NAMES:
            content = path.read_text(encoding="utf-8")
            meta, _ = parse_frontmatter(content)
            skill_id = rel.parent.as_posix() if rel.parent != Path(".") else path.stem
            name = meta.get("name") or rel.parent.name or path.stem
            desc = extract_first_summary(content)
            inherited = tree.get_inherited_rules(path, skip_external=True)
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
