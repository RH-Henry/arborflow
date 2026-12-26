"""Install a local or GitHub skill directly into an ArborFlow tree and re-sync routers."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence

from arborflow.compiler import TokenReport, compute_token_report, sync_targets
from arborflow.linter import LintIssue, lint_tree
from arborflow.tree import parse_frontmatter, scan_skill_tree, slugify


IGNORE_NAMES = {".git", "__pycache__", ".arborflow", ".pytest_cache", ".DS_Store", "node_modules"}


@dataclass
class AddResult:
    skill_name: str
    installed_path: Path
    issues: List[LintIssue]
    synced_files: List[Path]
    token_report: TokenReport


def _is_git_url(source: str) -> bool:
    s = source.strip()
    return (
        s.startswith("https://")
        or s.startswith("http://")
        or s.startswith("git@")
        or s.endswith(".git")
    )


def _find_skill_source_dir(base: Path) -> Path:
    """Locate the directory containing SKILL.md inside a cloned repo or local folder."""
    if base.is_file() and base.name.lower() == "skill.md":
        return base.parent
    if (base / "SKILL.md").is_file() or (base / "skill.md").is_file():
        return base
    # Check common subdirectories like skills/<name>/SKILL.md
    candidates = sorted(
        p.parent
        for p in base.rglob("SKILL.md")
        if not any(part in IGNORE_NAMES for part in p.relative_to(base).parts)
    )
    if len(candidates) == 1:
        return candidates[0]
    if len(candidates) > 1:
        names = ", ".join(str(c.relative_to(base)) for c in candidates[:5])
        raise ValueError(
            f"Multiple SKILL.md files found in '{base}' ({names}). Pass a direct path to one skill directory."
        )
    raise FileNotFoundError(f"No SKILL.md found in '{base}'.")


def _detect_skill_name(skill_dir: Path, fallback: str) -> str:
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.is_file():
        skill_md = skill_dir / "skill.md"
    if skill_md.is_file():
        meta, _ = parse_frontmatter(skill_md.read_text(encoding="utf-8"))
        if meta.get("name"):
            return slugify(meta["name"])
    return slugify(fallback)


def _copy_skill_dir(src: Path, dst: Path) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(
        src,
        dst,
        ignore=lambda _d, names: [n for n in names if n in IGNORE_NAMES],
    )


def add_skill(
    source: str,
    skills_root: Path,
    into: str = "",
    name: Optional[str] = None,
    project_root: Optional[Path] = None,
    targets: Sequence[str] = ("agents", "claude", "cursor"),
    do_sync: bool = True,
) -> AddResult:
    """Install a skill from a local path or GitHub URL into the tree, lint it, and re-sync routers."""
    skills_root = skills_root.resolve()
    skills_root.mkdir(parents=True, exist_ok=True)
    proj = (project_root or skills_root.parent).resolve()

    tmp_dir: Optional[Path] = None
    try:
        if _is_git_url(source):
            tmp_dir = Path(tempfile.mkdtemp(prefix="arborflow-add-"))
            proc = subprocess.run(
                ["git", "clone", "--depth", "1", source, str(tmp_dir / "repo")],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode != 0:
                raise RuntimeError(f"git clone failed for '{source}': {(proc.stderr or proc.stdout).strip()}")
            src_root = tmp_dir / "repo"
            fallback_name = source.rstrip("/").split("/")[-1].removesuffix(".git")
        else:
            src_root = Path(source).expanduser().resolve()
            if not src_root.exists():
                raise FileNotFoundError(f"Source path not found: '{source}'")
            fallback_name = src_root.parent.name if src_root.is_file() else src_root.name

        if src_root.is_file():
            skill_name = slugify(name) if name else _detect_skill_name(src_root.parent, fallback_name)
            dest_dir = skills_root / into.strip("/") / skill_name if into.strip("/") else skills_root / skill_name
            dest_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_root, dest_dir / "SKILL.md")
        else:
            skill_src = _find_skill_source_dir(src_root)
            skill_name = slugify(name) if name else _detect_skill_name(skill_src, fallback_name)
            branch = into.strip("/")
            dest_dir = (skills_root / branch / skill_name) if branch else (skills_root / skill_name)
            _copy_skill_dir(skill_src, dest_dir)
    finally:
        if tmp_dir is not None and tmp_dir.exists():
            shutil.rmtree(tmp_dir, ignore_errors=True)

    # Re-scan tree, lint, sync routers, and compute fresh token budget
    tree = scan_skill_tree(skills_root)
    issues = lint_tree(tree)
    synced: List[Path] = []
    if do_sync and targets:
        synced = sync_targets(tree, proj, targets=targets)
    report = compute_token_report(tree, proj)

    return AddResult(
        skill_name=skill_name,
        installed_path=dest_dir,
        issues=issues,
        synced_files=synced,
        token_report=report,
    )
