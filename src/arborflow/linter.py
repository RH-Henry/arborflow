"""Static linter and validator for ArborFlow skill trees and .flow workflows."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Set

from arborflow.dsl import FlowSyntaxError, parse_flow
from arborflow.tree import PathSecurityError, SkillTree, parse_frontmatter


@dataclass
class LintIssue:
    severity: str  # "error", "warning", "info"
    code: str
    message: str
    path: Path
    line: int | None = None

    def format(self, base: Path | None = None) -> str:
        rel = self.path
        if base is not None:
            try:
                rel = self.path.relative_to(base)
            except ValueError:
                pass
        loc = f"{rel}:{self.line}" if self.line else str(rel)
        return f"[{self.severity.upper()}] {self.code} ({loc}): {self.message}"


def lint_tree(tree: SkillTree, max_depth: int = 4) -> List[LintIssue]:
    """Validate all skills and .flow workflows in a SkillTree."""
    issues: List[LintIssue] = []
    referenced_skills: Set[Path] = set()
    flow_edges: Dict[Path, List[Path]] = {}

    # 0. Report any external symlinks/paths rejected during tree scan
    for link_path, target_path in tree.rejected_external_paths:
        issues.append(
            LintIssue(
                severity="error",
                code="AF104",
                message=f"External symlink/path rejected (resolves outside allowed roots to '{target_path}').",
                path=link_path,
            )
        )

    # 1. Check skills metadata & depth
    for skill in tree.skills.values():
        content = skill.path.read_text(encoding="utf-8")
        meta, _ = parse_frontmatter(content)
        if not meta.get("description"):
            issues.append(
                LintIssue(
                    severity="warning",
                    code="AF001",
                    message="Skill is missing YAML frontmatter 'description' (improves router accuracy).",
                    path=skill.path,
                )
            )
        if skill.depth > max_depth:
            issues.append(
                LintIssue(
                    severity="warning",
                    code="AF002",
                    message=f"Skill nesting depth is {skill.depth} (recommended <= {max_depth}).",
                    path=skill.path,
                )
            )

    # 2. Parse & validate every .flow file
    for flow in tree.flows.values():
        source = flow.path.read_text(encoding="utf-8")
        try:
            inspection = parse_flow(source, path=flow.path)
        except FlowSyntaxError as exc:
            issues.append(
                LintIssue(
                    severity="error",
                    code="AF100",
                    message=str(exc),
                    path=flow.path,
                    line=exc.line,
                )
            )
            continue

        # Check unbounded while loops
        for line, has_guard in inspection.while_loops:
            if not has_guard:
                issues.append(
                    LintIssue(
                        severity="error",
                        code="AF101",
                        message="Unbounded 'while True:' loop without a 'break' statement.",
                        path=flow.path,
                        line=line,
                    )
                )

        # Check skill/rule/flow references using separate type-strict resolvers
        edges: List[Path] = []
        for ref in inspection.skill_refs:
            try:
                if ref.kind in {"call", "check"}:
                    resolved = tree.resolve_skill(ref.target, relative_to=flow.path)
                elif ref.kind == "use":
                    resolved = tree.resolve_rule(ref.target, relative_to=flow.path)
                elif ref.kind == "run_flow":
                    resolved = tree.resolve_flow(ref.target, relative_to=flow.path)
                else:
                    resolved = None
            except PathSecurityError as exc:
                issues.append(
                    LintIssue(
                        severity="error",
                        code="AF104",
                        message=str(exc),
                        path=flow.path,
                        line=ref.line,
                    )
                )
                continue

            if resolved is None:
                issues.append(
                    LintIssue(
                        severity="error",
                        code="AF102",
                        message=f"Broken {ref.kind}() target '{ref.target}': matching file not found in skill tree.",
                        path=flow.path,
                        line=ref.line,
                    )
                )
            else:
                if ref.kind in {"call", "check"}:
                    referenced_skills.add(resolved.resolve())
                if ref.kind == "run_flow":
                    edges.append(resolved.resolve())
        flow_edges[flow.path.resolve()] = edges

    # 3. Detect circular run_flow() cycles
    visited: Set[Path] = set()
    stack: Set[Path] = set()

    def dfs(node: Path) -> None:
        visited.add(node)
        stack.add(node)
        for nxt in flow_edges.get(node, []):
            if nxt in stack:
                issues.append(
                    LintIssue(
                        severity="error",
                        code="AF103",
                        message=f"Circular workflow dependency detected involving '{nxt.name}'.",
                        path=node,
                    )
                )
            elif nxt not in visited:
                dfs(nxt)
        stack.remove(node)

    for fpath in flow_edges:
        if fpath not in visited:
            dfs(fpath)

    # 4. Report orphan skills if at least one flow exists
    if tree.flows:
        for skill in tree.skills.values():
            if skill.path.resolve() not in referenced_skills:
                issues.append(
                    LintIssue(
                        severity="info",
                        code="AF200",
                        message=f"Skill '{skill.skill_id}' is not referenced by any .flow file.",
                        path=skill.path,
                    )
                )

    return issues
