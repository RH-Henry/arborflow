"""Safe Python-like workflow DSL parser and static analyzer (zero external dependencies)."""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Set, Tuple


class FlowSyntaxError(Exception):
    """Raised when a .flow file contains invalid or disallowed syntax."""

    def __init__(self, message: str, line: Optional[int] = None, path: Optional[Path] = None):
        loc = ""
        if path is not None:
            loc += f"{path}"
        if line is not None:
            loc += f":{line}"
        prefix = f"[{loc}] " if loc else ""
        super().__init__(f"{prefix}{message}")
        self.line = line
        self.path = path


ALLOWED_CALLS: Set[str] = {
    # Workflow / agent primitives
    "call",
    "check",
    "parallel",
    "gate",
    "use",
    "input",
    "log",
    "shell",
    "run_flow",
    # Safe pure helpers
    "range",
    "len",
    "str",
    "int",
    "float",
    "bool",
    "min",
    "max",
    "abs",
    "round",
    "lower",
    "upper",
    "strip",
    "contains",
    "join",
    "split",
    "get",
}

ALLOWED_AST_NODES = (
    ast.Module,
    ast.Assign,
    ast.AugAssign,
    ast.Expr,
    ast.If,
    ast.For,
    ast.While,
    ast.Break,
    ast.Continue,
    ast.Pass,
    ast.Return,
    # Expressions
    ast.Name,
    ast.Load,
    ast.Store,
    ast.Constant,
    ast.JoinedStr,
    ast.FormattedValue,
    ast.List,
    ast.Tuple,
    ast.Dict,
    ast.Subscript,
    ast.Slice,
    ast.Attribute,
    ast.Call,
    ast.keyword,
    ast.BinOp,
    ast.UnaryOp,
    ast.BoolOp,
    ast.Compare,
    ast.IfExp,
    # Operators
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.FloorDiv,
    ast.Mod,
    ast.And,
    ast.Or,
    ast.Not,
    ast.UAdd,
    ast.USub,
    ast.Eq,
    ast.NotEq,
    ast.Lt,
    ast.LtE,
    ast.Gt,
    ast.GtE,
    ast.In,
    ast.NotIn,
)


@dataclass
class SkillRef:
    kind: str  # "call", "check", "use", "run_flow"
    target: str
    line: int


@dataclass
class FlowInspection:
    path: Optional[Path]
    tree: ast.Module
    skill_refs: List[SkillRef] = field(default_factory=list)
    gates: List[Tuple[int, str]] = field(default_factory=list)
    while_loops: List[Tuple[int, bool]] = field(default_factory=list)  # (line, has_break_or_bound)
    has_parallel: bool = False
    has_shell: bool = False
    variables: Set[str] = field(default_factory=set)


def parse_flow(source: str, path: Optional[Path] = None) -> FlowInspection:
    """Parse and statically validate a .flow script."""
    try:
        module = ast.parse(source, filename=str(path or "<flow>"), mode="exec")
    except SyntaxError as exc:
        raise FlowSyntaxError(f"Syntax error: {exc.msg}", line=exc.lineno, path=path) from exc

    inspection = FlowInspection(path=path, tree=module)

    for node in ast.walk(module):
        if not isinstance(node, ALLOWED_AST_NODES):
            raise FlowSyntaxError(
                f"Disallowed construct '{type(node).__name__}'. "
                "ArborFlow scripts only allow safe workflow statements and expressions.",
                line=getattr(node, "lineno", None),
                path=path,
            )

        if isinstance(node, ast.Attribute):
            if node.attr.startswith("_"):
                raise FlowSyntaxError(
                    f"Access to private/dunder attribute '{node.attr}' is forbidden.",
                    line=node.lineno,
                    path=path,
                )

        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name):
                raise FlowSyntaxError(
                    "Only direct primitive/helper calls are allowed (no method calls on arbitrary objects).",
                    line=node.lineno,
                    path=path,
                )
            func_name = node.func.id
            if func_name not in ALLOWED_CALLS:
                raise FlowSyntaxError(
                    f"Unknown function '{func_name}()'. Allowed: {', '.join(sorted(ALLOWED_CALLS))}",
                    line=node.lineno,
                    path=path,
                )

            if func_name in {"call", "check", "use", "run_flow"}:
                if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    inspection.skill_refs.append(
                        SkillRef(kind=func_name, target=node.args[0].value, line=node.lineno)
                    )
            elif func_name == "gate":
                prompt = ""
                if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    prompt = node.args[0].value
                inspection.gates.append((node.lineno, prompt))
            elif func_name == "parallel":
                inspection.has_parallel = True
            elif func_name == "shell":
                inspection.has_shell = True

        if isinstance(node, ast.Assign):
            for target in node.targets:
                _collect_assigned_names(target, inspection.variables)
        elif isinstance(node, ast.For):
            _collect_assigned_names(node.target, inspection.variables)
        elif isinstance(node, ast.While):
            is_unbounded_true = (
                isinstance(node.test, ast.Constant)
                and node.test.value is True
                and not _contains_break(node.body)
            )
            inspection.while_loops.append((node.lineno, not is_unbounded_true))

    return inspection


def _collect_assigned_names(target: ast.AST, out: Set[str]) -> None:
    if isinstance(target, ast.Name):
        out.add(target.id)
    elif isinstance(target, (ast.Tuple, ast.List)):
        for elt in target.elts:
            _collect_assigned_names(elt, out)


def _contains_break(stmts: List[ast.stmt]) -> bool:
    for stmt in stmts:
        for sub in ast.walk(stmt):
            if isinstance(sub, ast.Break):
                return True
    return False
