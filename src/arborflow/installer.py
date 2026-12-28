"""Install a local or GitHub skill directly into an ArborFlow tree and re-sync routers."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence

from arborflow.compiler import TokenReport, compute_token_report, sync_targets
from arborflow.linter import LintIssue, lint_tree
from arborflow.tree import (
    PathSecurityError,
    ensure_within_roots,
    is_within_roots,
    parse_frontmatter,
    scan_skill_tree,
    slugify,
)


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


def _validate_branch_relpath(into: str) -> Path:
    if "\x00" in into:
        raise PathSecurityError("Security error: target branch contains null byte.")
    raw = into.strip().replace("\\", "/")
    if not raw:
        return Path("")
    if raw.startswith("/") or re.match(r"^[a-zA-Z]:", raw) or Path(raw).is_absolute():
        raise PathSecurityError(f"Security error: target branch '{into}' must be a relative path inside skills root.")
    trimmed = raw.rstrip("/")
    parts = trimmed.split("/")
    for part in parts:
        if part in {"", ".", ".."}:
            raise PathSecurityError(f"Security error: target branch '{into}' contains disallowed path segment '{part}'.")
    return Path(*parts)


def _validate_skill_folder_name(name: str) -> str:
    if "\x00" in name:
        raise PathSecurityError("Security error: skill name contains null byte.")
    if not name or name in {".", ".."} or "/" in name or "\\" in name:
        raise PathSecurityError(f"Security error: invalid skill folder name '{name}'.")
    return name


def _assert_no_escaping_symlinks(src_dir: Path, boundary: Path) -> None:
    resolved_boundary = boundary.resolve()
    for dirpath, dirnames, filenames in os.walk(src_dir, followlinks=False):
        cur = Path(dirpath)
        kept_dirs: List[str] = []
        for dname in dirnames:
            if dname in IGNORE_NAMES:
                continue
            dpath = cur / dname
            if dpath.is_symlink():
                target = dpath.resolve(strict=False)
                if not target.exists() or not is_within_roots(target, (resolved_boundary,)):
                    raise PathSecurityError(
                        f"Security error: symlink directory '{dpath}' escapes source boundary '{resolved_boundary}'."
                    )
                continue
            kept_dirs.append(dname)
        dirnames[:] = kept_dirs

        for fname in filenames:
            if fname in IGNORE_NAMES:
                continue
            fpath = cur / fname
            if fpath.is_symlink():
                target = fpath.resolve(strict=False)
                if not target.exists() or not is_within_roots(target, (resolved_boundary,)):
                    raise PathSecurityError(
                        f"Security error: symlink '{fpath}' escapes source boundary '{resolved_boundary}'."
                    )


def _find_skill_source_dir(base: Path) -> Path:
    """Locate the directory containing SKILL.md inside a cloned repo or local folder."""
    if base.is_file() and base.name.lower() == "skill.md":
        return base.parent
    if (base / "SKILL.md").is_file() or (base / "skill.md").is_file():
        return base
    candidates: List[Path] = []
    for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
        dirnames[:] = [
            d for d in sorted(dirnames)
            if d not in IGNORE_NAMES and not (Path(dirpath) / d).is_symlink()
        ]
        if "SKILL.md" in filenames or "skill.md" in filenames:
            candidates.append(Path(dirpath))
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


def _swap_staged_dir(staging: Path, dst: Path, *, force: bool) -> None:
    if dst.exists() or dst.is_symlink():
        if not force:
            raise FileExistsError(
                f"Destination already exists: '{dst}'. Refusing to overwrite without --force."
            )
        backup_parent = Path(tempfile.mkdtemp(prefix=f".{dst.name}.bak-", dir=str(dst.parent)))
        backup = backup_parent / dst.name
        dst.rename(backup)
        try:
            staging.rename(dst)
        except Exception:
            if backup.exists() and not dst.exists():
                backup.rename(dst)
            raise
        finally:
            shutil.rmtree(backup_parent, ignore_errors=True)
    else:
        staging.rename(dst)


def _install_skill_dir_safely(src: Path, dst: Path, *, force: bool, source_boundary: Path) -> None:
    _assert_no_escaping_symlinks(src, source_boundary)
    if (dst.exists() or dst.is_symlink()) and not force:
        raise FileExistsError(
            f"Destination already exists: '{dst}'. Refusing to overwrite without --force."
        )
    dst.parent.mkdir(parents=True, exist_ok=True)
    stage_parent = Path(tempfile.mkdtemp(prefix=f".{dst.name}.stage-", dir=str(dst.parent)))
    staging = stage_parent / "payload"
    try:
        shutil.copytree(
            src,
            staging,
            symlinks=False,
            ignore=lambda _d, names: [n for n in names if n in IGNORE_NAMES],
        )
        _swap_staged_dir(staging, dst, force=force)
    finally:
        shutil.rmtree(stage_parent, ignore_errors=True)


def _install_single_skill_file_safely(src_file: Path, dst: Path, *, force: bool) -> None:
    if (dst.exists() or dst.is_symlink()) and not force:
        raise FileExistsError(
            f"Destination already exists: '{dst}'. Refusing to overwrite without --force."
        )
    dst.parent.mkdir(parents=True, exist_ok=True)
    stage_parent = Path(tempfile.mkdtemp(prefix=f".{dst.name}.stage-", dir=str(dst.parent)))
    staging = stage_parent / "payload"
    try:
        staging.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_file, staging / "SKILL.md")
        _swap_staged_dir(staging, dst, force=force)
    finally:
        shutil.rmtree(stage_parent, ignore_errors=True)


def add_skill(
    source: str,
    skills_root: Path,
    into: str = "",
    name: Optional[str] = None,
    project_root: Optional[Path] = None,
    targets: Sequence[str] = ("agents", "claude", "cursor"),
    do_sync: bool = True,
    force: bool = False,
    router_mode: str = "full",
    router_budget: Optional[int] = None,
) -> AddResult:
    """Install a skill from a local path or GitHub URL into the tree, lint it, and re-sync routers."""
    skills_root = skills_root.resolve()
    skills_root.mkdir(parents=True, exist_ok=True)
    proj = (project_root or skills_root.parent).resolve()
    branch_rel = _validate_branch_relpath(into)

    tmp_dir: Optional[Path] = None
    try:
        if source.strip().startswith("-"):
            raise PathSecurityError(f"Security error: refusing git option-like source '{source}'.")
        if _is_git_url(source):
            tmp_dir = Path(tempfile.mkdtemp(prefix="arborflow-add-"))
            proc = subprocess.run(
                ["git", "clone", "--depth", "1", "--", source, str(tmp_dir / "repo")],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode != 0:
                raise RuntimeError(f"git clone failed for '{source}': {(proc.stderr or proc.stdout).strip()}")
            src_root = (tmp_dir / "repo").resolve()
            source_boundary = src_root
            fallback_name = source.rstrip("/").split("/")[-1].removesuffix(".git")
        else:
            raw_src = Path(source).expanduser()
            if raw_src.is_symlink():
                ensure_within_roots(raw_src, (raw_src.parent.resolve(),), label="skill source")
            src_root = raw_src.resolve()
            if not src_root.exists():
                raise FileNotFoundError(f"Source path not found: '{source}'")
            source_boundary = src_root.parent if src_root.is_file() else src_root
            fallback_name = src_root.parent.name if src_root.is_file() else src_root.name

        if src_root.is_file():
            skill_name = _validate_skill_folder_name(
                slugify(name) if name else _detect_skill_name(src_root.parent, fallback_name)
            )
            raw_dest = (skills_root / branch_rel / skill_name) if str(branch_rel) not in {"", "."} else (skills_root / skill_name)
            dest_dir = ensure_within_roots(raw_dest, (skills_root,), label="install destination")
            if dest_dir == skills_root:
                raise PathSecurityError("Security error: refusing to overwrite skills root directory.")
            _install_single_skill_file_safely(src_root, dest_dir, force=force)
        else:
            skill_src = _find_skill_source_dir(src_root)
            skill_name = _validate_skill_folder_name(
                slugify(name) if name else _detect_skill_name(skill_src, fallback_name)
            )
            raw_dest = (skills_root / branch_rel / skill_name) if str(branch_rel) not in {"", "."} else (skills_root / skill_name)
            dest_dir = ensure_within_roots(raw_dest, (skills_root,), label="install destination")
            if dest_dir == skills_root:
                raise PathSecurityError("Security error: refusing to overwrite skills root directory.")
            _install_skill_dir_safely(skill_src, dest_dir, force=force, source_boundary=source_boundary)
    finally:
        if tmp_dir is not None and tmp_dir.exists():
            shutil.rmtree(tmp_dir, ignore_errors=True)

    # Re-scan tree, lint, sync routers, and compute fresh token budget
    tree = scan_skill_tree(skills_root)
    issues = lint_tree(tree)
    synced: List[Path] = []
    if do_sync and targets:
        synced = sync_targets(
            tree,
            proj,
            targets=targets,
            router_mode=router_mode,
            router_budget=router_budget,
        )
    report = compute_token_report(
        tree,
        proj,
        router_mode=router_mode,
        router_budget=router_budget,
    )

    return AddResult(
        skill_name=skill_name,
        installed_path=dest_dir,
        issues=issues,
        synced_files=synced,
        token_report=report,
    )
