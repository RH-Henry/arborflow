"""ASCII tree and Mermaid flowchart visualizer for skill trees and .flow workflows."""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Dict, List, Optional

from arborflow.dsl import parse_flow
from arborflow.tree import SkillTree


def render_ascii_tree(tree: SkillTree) -> str:
    """Render a clean terminal directory tree with token badges."""
    lines: List[str] = [f"{tree.root.name}/"]

    # Build nested dict of relative paths
    structure: Dict[str, dict] = {}
    entries: List[tuple[str, str]] = []

    for r in tree.rules:
        entries.append((r.rule_id, f"[rule:{r.scope}, ~{r.tokens} tok]"))
    for fid, f in tree.flows.items():
        entries.append((f"{fid}.flow", f"[flow, ~{f.tokens} tok]"))
    for sid, s in tree.skills.items():
        rel_skill = s.path.relative_to(tree.root).as_posix()
        entries.append((rel_skill, f"[skill, ~{s.tokens} tok]"))

    for rel_path, badge in sorted(entries):
        parts = rel_path.split("/")
        cur = structure
        for part in parts[:-1]:
            cur = cur.setdefault(part, {})
        cur[parts[-1]] = badge

    def walk(node: Dict[str, object], prefix: str = "") -> None:
        keys = sorted(node.keys())
        for idx, key in enumerate(keys):
            is_last = idx == len(keys) - 1
            connector = "└── " if is_last else "├── "
            val = node[key]
            if isinstance(val, dict):
                lines.append(f"{prefix}{connector}{key}/")
                walk(val, prefix + ("    " if is_last else "│   "))
            else:
                lines.append(f"{prefix}{connector}{key}  {val}")

    walk(structure)
    return "\n".join(lines)


def render_flow_mermaid(flow_path: Path) -> str:
    """Generate a Mermaid flowchart TD representing a .flow workflow's control flow."""
    source = flow_path.read_text(encoding="utf-8")
    inspection = parse_flow(source, path=flow_path)

    lines: List[str] = ["flowchart TD"]
    counter = 0

    def next_id(prefix: str = "N") -> str:
        nonlocal counter
        counter += 1
        return f"{prefix}{counter}"

    def safe_label(text: str) -> str:
        return text.replace('"', "'").replace("\n", " ")[:60]

    start_id = next_id("S")
    lines.append(f'    {start_id}(["Start: {safe_label(flow_path.name)}"])')
    prev_ids = [start_id]

    seen_edges = set()

    def link_all(from_ids: List[str], to_id: str, edge_label: Optional[str] = None) -> None:
        for fid in from_ids:
            key = (fid, to_id, edge_label)
            if key in seen_edges:
                continue
            seen_edges.add(key)
            if edge_label:
                lines.append(f'    {fid} -->|"{safe_label(edge_label)}"| {to_id}')
            else:
                lines.append(f"    {fid} --> {to_id}")

    def emit_stmts(stmts: List[ast.stmt], incoming: List[str]) -> List[str]:
        cur = incoming
        for stmt in stmts:
            if isinstance(stmt, ast.If):
                is_gate = (
                    isinstance(stmt.test, ast.Call)
                    and isinstance(stmt.test.func, ast.Name)
                    and stmt.test.func.id == "gate"
                )
                if is_gate:
                    cond_id = next_id("GATE")
                    arg0 = ast.unparse(stmt.test.args[0]).strip("'\"") if stmt.test.args else "Approve?"
                    lines.append(f'    {cond_id}{{{{"Gate: {safe_label(arg0)}"}}}}')
                else:
                    cond_id = next_id("IF")
                    cond_src = ast.unparse(stmt.test)
                    lines.append(f'    {cond_id}{{"{safe_label(cond_src)}?"}}')
                link_all(cur, cond_id)
                yes_end = emit_stmts(stmt.body, [cond_id])
                no_end = emit_stmts(stmt.orelse, [cond_id]) if stmt.orelse else [cond_id]
                cur = list(dict.fromkeys(yes_end + no_end))
            elif isinstance(stmt, (ast.For, ast.While)):
                loop_id = next_id("LOOP")
                header = (
                    f"for {ast.unparse(stmt.target)} in {ast.unparse(stmt.iter)}"
                    if isinstance(stmt, ast.For)
                    else f"while {ast.unparse(stmt.test)}"
                )
                lines.append(f'    {loop_id}{{"{safe_label(header)}"}}')
                link_all(cur, loop_id)
                body_end = emit_stmts(stmt.body, [loop_id])
                for bid in body_end:
                    lines.append(f'    {bid} -->|"next"| {loop_id}')
                cur = [loop_id]
            else:
                # Extract call / check / parallel / gate inside assignment or expr
                call_node = _find_primary_call(stmt)
                if call_node is None:
                    continue
                fname = call_node.func.id  # type: ignore[union-attr]
                if fname == "parallel":
                    fork_id = next_id("PAR")
                    join_id = next_id("JOIN")
                    lines.append(f'    {fork_id}["parallel fork"]')
                    lines.append(f'    {join_id}["parallel join"]')
                    link_all(cur, fork_id)
                    for arg in call_node.args:
                        if isinstance(arg, ast.Call) and isinstance(arg.func, ast.Name) and arg.args:
                            target = ast.unparse(arg.args[0]).strip("'\"")
                            branch_id = next_id("CALL")
                            lines.append(f'    {branch_id}["{arg.func.id}: {safe_label(target)}"]')
                            lines.append(f"    {fork_id} --> {branch_id}")
                            lines.append(f"    {branch_id} --> {join_id}")
                    cur = [join_id]
                elif fname in {"call", "check", "gate", "run_flow"}:
                    nid = next_id(fname.upper())
                    arg0 = ast.unparse(call_node.args[0]).strip("'\"") if call_node.args else ""
                    if fname == "gate":
                        lines.append(f'    {nid}{{{{"Gate: {safe_label(arg0)}"}}}}')
                    else:
                        lines.append(f'    {nid}["{fname}: {safe_label(arg0)}"]')
                    link_all(cur, nid)
                    cur = [nid]
        return cur

    end_nodes = emit_stmts(inspection.tree.body, prev_ids)
    done_id = next_id("E")
    lines.append(f'    {done_id}(["Done"])')
    link_all(end_nodes, done_id)
    return "\n".join(lines)


def _find_primary_call(stmt: ast.stmt) -> Optional[ast.Call]:
    val = None
    if isinstance(stmt, ast.Assign):
        val = stmt.value
    elif isinstance(stmt, ast.Expr):
        val = stmt.value
    if isinstance(val, ast.Call) and isinstance(val.func, ast.Name):
        if val.func.id in {"call", "check", "parallel", "gate", "run_flow"}:
            return val
    return None
