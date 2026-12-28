"""0-token deterministic workflow runtime with checkpointing and crash resume."""

from __future__ import annotations

import ast
import hashlib
import json
import operator
import subprocess
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from arborflow.adapters import (
    AdapterExecutionError,
    AgentRequest,
    AgentResult,
    BaseAdapter,
    build_adapter,
    resolve_model,
)
from arborflow.dsl import parse_flow
from arborflow.tree import SkillTree, atomic_write_text, ensure_within_roots


class _BreakSignal(Exception):
    pass


class _ContinueSignal(Exception):
    pass


class _ReturnSignal(Exception):
    def __init__(self, value: Any):
        self.value = value


class FlowRuntimeError(Exception):
    pass


class BudgetExceededError(FlowRuntimeError):
    """Raised when a workflow hits its configured max_calls or max_tokens safety cap."""


@dataclass
class RunReport:
    run_id: str
    flow_path: Path
    adapter: str
    control_ops: int = 0
    agent_calls: int = 0
    cached_replays: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    thinking_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    usage_source: str = "estimated"
    simulated: bool = False
    return_value: Any = None
    logs: List[str] = field(default_factory=list)
    state_file: Optional[Path] = None


_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
}

_CMP_OPS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
}


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _digest_value(val: Any) -> Any:
    if isinstance(val, AgentResult):
        return {"ok": val.ok, "text": val.text, "data": val.data}
    if isinstance(val, (list, tuple)):
        return [_digest_value(v) for v in val]
    if isinstance(val, dict):
        return {str(k): _digest_value(v) for k, v in sorted(val.items(), key=lambda kv: str(kv[0]))}
    return val


class FlowRunner:
    """Executes .flow ASTs deterministically in 0 tokens, invoking agents only on call/check/parallel."""

    def __init__(
        self,
        tree: SkillTree,
        adapter: BaseAdapter,
        inputs: Optional[Dict[str, Any]] = None,
        auto_approve: bool = False,
        allow_shell: bool = False,
        max_loop_iters: int = 50,
        max_calls: Optional[int] = 25,
        max_tokens: Optional[int] = None,
        continuous: bool = False,
        state_dir: Optional[Path] = None,
        run_id: Optional[str] = None,
        resume: bool = False,
        allow_stale_resume: bool = False,
        parallel_policy: str = "serialize",
        workspace_root: Optional[Path] = None,
        gate_handler: Optional[Callable[[str], bool]] = None,
        verbose: bool = True,
    ):
        if parallel_policy not in {"serialize", "fail", "allow"}:
            raise ValueError(f"Invalid parallel_policy '{parallel_policy}'. Use serialize, fail, or allow.")
        self.tree = tree
        self.adapter = adapter
        self.inputs = dict(inputs or {})
        self.auto_approve = auto_approve
        self.allow_shell = allow_shell
        self.continuous = continuous
        self.max_loop_iters = None if continuous else max_loop_iters
        # Keep explicit 0 as an exhausted cap (never coerce 0 -> None/unlimited!).
        self.max_calls = None if continuous else max_calls
        self.max_tokens = None if continuous else max_tokens
        self.state_dir = state_dir or (tree.root.parent / ".arborflow" / "runs")
        self.run_id = run_id or uuid.uuid4().hex[:10]
        self.resume = resume
        self.allow_stale_resume = allow_stale_resume
        self.parallel_policy = parallel_policy
        self.workspace_root = Path(workspace_root).resolve() if workspace_root is not None else self.tree.root.parent.resolve()
        self.gate_handler = gate_handler
        self.verbose = verbose
        self._adapter_cache: Dict[str, BaseAdapter] = {adapter.name: adapter}

        self.env: Dict[str, Any] = {}
        self.extra_rules: List[Path] = []
        self._step_counter = 0
        self._subflow_counter = 0
        self._usage_sources: set[str] = set()
        self._checkpoints: Dict[str, Dict[str, Any]] = {}
        self._current_flow_path: Optional[Path] = None
        self._flow_sha256: str = ""
        self._execution_digest: str = ""
        self._report: Optional[RunReport] = None

    def _is_simulated(self) -> bool:
        return self.adapter.name in {"mock", "dry-run"}

    def _is_dry_run(self) -> bool:
        return self.adapter.name == "dry-run"

    def _inputs_sha256(self) -> str:
        raw = json.dumps(_digest_value(self.inputs), sort_keys=True, ensure_ascii=False, default=str)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]

    def _advance_digest(self, *parts: Any) -> None:
        payload = json.dumps([_digest_value(p) for p in parts], sort_keys=True, ensure_ascii=False, default=str)
        self._execution_digest = hashlib.sha256(
            f"{self._execution_digest}|{payload}".encode("utf-8")
        ).hexdigest()[:32]

    def run(self, flow_path: Path) -> RunReport:
        flow_path = ensure_within_roots(Path(flow_path), self.tree.allowed_roots, label="flow file")
        if flow_path.suffix != ".flow" or not flow_path.is_file():
            raise FlowRuntimeError(f"Flow file not found or invalid extension: '{flow_path}'")
        self._current_flow_path = flow_path
        source = flow_path.read_text(encoding="utf-8")
        self._flow_sha256 = hashlib.sha256(source.encode("utf-8")).hexdigest()[:12]
        self._execution_digest = hashlib.sha256(self._inputs_sha256().encode("utf-8")).hexdigest()[:32]
        inspection = parse_flow(source, path=flow_path)

        state_file = None if self._is_dry_run() else (self.state_dir / f"{self.run_id}.json")
        self._report = RunReport(
            run_id=self.run_id,
            flow_path=flow_path,
            adapter=self.adapter.name,
            simulated=self._is_simulated(),
            usage_source="simulated" if self._is_dry_run() else "estimated",
            state_file=state_file,
        )

        if self.resume and not self._is_dry_run() and state_file is not None and state_file.is_file():
            try:
                saved = json.loads(state_file.read_text(encoding="utf-8"))
                if not isinstance(saved, dict):
                    raise ValueError("top-level checkpoint JSON must be an object")
            except (json.JSONDecodeError, OSError, ValueError) as exc:
                raise FlowRuntimeError(f"Corrupted checkpoint file '{state_file}': {exc}") from exc

            saved_sim = saved.get("simulated")
            if saved_sim is not None and bool(saved_sim) != self._is_simulated():
                saved_mode = "simulated" if saved_sim else "live"
                cur_mode = "simulated" if self._is_simulated() else "live"
                raise FlowRuntimeError(
                    f"Refusing to resume a {saved_mode} checkpoint with a {cur_mode} adapter "
                    f"(saved adapter='{saved.get('adapter')}', current='{self.adapter.name}')."
                )

            saved_hash = saved.get("flow_sha256")
            if saved_hash and saved_hash != self._flow_sha256:
                if not self.allow_stale_resume:
                    raise FlowRuntimeError(
                        f"Flow '{flow_path.name}' changed since checkpoint (was {saved_hash}, now {self._flow_sha256}). "
                        "Start a new --run-id or pass --allow-stale-resume (modified steps will still invalidate)."
                    )
                self._emit(
                    f"[warn] '{flow_path.name}' changed since checkpoint (was {saved_hash}, now {self._flow_sha256}). "
                    "Re-checking per-step fingerprints."
                )
            self._checkpoints = dict(saved.get("checkpoints", {}))

        try:
            self._exec_block(inspection.tree.body)
        except _ReturnSignal as ret:
            self._report.return_value = ret.value

        self._save_state()
        return self._report

    def _save_state(self) -> None:
        if self._is_dry_run() or not self._report or not self._report.state_file:
            return
        payload = {
            "run_id": self.run_id,
            "flow": str(self._current_flow_path),
            "flow_sha256": self._flow_sha256,
            "inputs_sha256": self._inputs_sha256(),
            "adapter": self.adapter.name,
            "simulated": self._is_simulated(),
            "checkpoints": self._checkpoints,
            "stats": {
                "control_ops": self._report.control_ops,
                "agent_calls": self._report.agent_calls,
                "cached_replays": self._report.cached_replays,
                "tokens_in": self._report.tokens_in,
                "tokens_out": self._report.tokens_out,
                "thinking_tokens": self._report.thinking_tokens,
                "cache_read_tokens": self._report.cache_read_tokens,
                "cache_write_tokens": self._report.cache_write_tokens,
                "usage_source": self._report.usage_source,
                "simulated": self._report.simulated,
            },
        }
        atomic_write_text(
            self._report.state_file,
            json.dumps(payload, indent=2, ensure_ascii=False),
        )

    def _emit(self, message: str) -> None:
        if self._report is not None:
            self._report.logs.append(message)
        if self.verbose:
            print(message, file=sys.stderr)

    def _exec_block(self, stmts: List[ast.stmt]) -> None:
        for stmt in stmts:
            self._exec_stmt(stmt)

    def _exec_stmt(self, stmt: ast.stmt) -> None:
        assert self._report is not None
        self._report.control_ops += 1

        if isinstance(stmt, ast.Pass):
            return
        if isinstance(stmt, ast.Break):
            raise _BreakSignal()
        if isinstance(stmt, ast.Continue):
            raise _ContinueSignal()
        if isinstance(stmt, ast.Return):
            val = self._eval(stmt.value) if stmt.value is not None else None
            raise _ReturnSignal(val)
        if isinstance(stmt, ast.Expr):
            self._eval(stmt.value)
            return
        if isinstance(stmt, ast.Assign):
            val = self._eval(stmt.value)
            for target in stmt.targets:
                self._assign(target, val)
            return
        if isinstance(stmt, ast.AugAssign):
            if not isinstance(stmt.target, ast.Name):
                raise FlowRuntimeError("Augmented assignment only supports simple variables.")
            cur = self._eval(stmt.target)
            rhs = self._eval(stmt.value)
            self.env[stmt.target.id] = _BIN_OPS[type(stmt.op)](cur, rhs)
            return
        if isinstance(stmt, ast.If):
            if self._eval(stmt.test):
                self._exec_block(stmt.body)
            else:
                self._exec_block(stmt.orelse)
            return
        if isinstance(stmt, ast.For):
            iterable = self._eval(stmt.iter)
            count = 0
            for item in iterable:
                count += 1
                if self.max_loop_iters is not None and count > self.max_loop_iters:
                    raise FlowRuntimeError(
                        f"For-loop exceeded safety cap of {self.max_loop_iters} iterations at line {stmt.lineno}. "
                        "Pass --continuous to allow unbounded loops."
                    )
                self._assign(stmt.target, item)
                try:
                    self._exec_block(stmt.body)
                except _ContinueSignal:
                    continue
                except _BreakSignal:
                    break
            else:
                self._exec_block(stmt.orelse)
            return
        if isinstance(stmt, ast.While):
            count = 0
            while self._eval(stmt.test):
                count += 1
                if self.max_loop_iters is not None and count > self.max_loop_iters:
                    raise FlowRuntimeError(
                        f"While-loop exceeded safety cap of {self.max_loop_iters} iterations at line {stmt.lineno}. "
                        "Pass --continuous to allow unbounded loops."
                    )
                try:
                    self._exec_block(stmt.body)
                except _ContinueSignal:
                    continue
                except _BreakSignal:
                    break
            else:
                self._exec_block(stmt.orelse)
            return

        raise FlowRuntimeError(f"Unsupported statement: {type(stmt).__name__}")

    def _assign(self, target: ast.AST, value: Any) -> None:
        if isinstance(target, ast.Name):
            self.env[target.id] = value
        elif isinstance(target, (ast.Tuple, ast.List)):
            seq = list(value)
            if len(seq) != len(target.elts):
                raise FlowRuntimeError(f"Cannot unpack {len(seq)} values into {len(target.elts)} variables.")
            for t, v in zip(target.elts, seq):
                self._assign(t, v)
        else:
            raise FlowRuntimeError(f"Unsupported assignment target: {type(target).__name__}")

    def _eval(self, node: ast.AST) -> Any:
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            if node.id in self.env:
                return self.env[node.id]
            raise FlowRuntimeError(f"Undefined variable '{node.id}' at line {node.lineno}.")
        if isinstance(node, ast.List):
            return [self._eval(e) for e in node.elts]
        if isinstance(node, ast.Tuple):
            return tuple(self._eval(e) for e in node.elts)
        if isinstance(node, ast.Dict):
            return {self._eval(k): self._eval(v) for k, v in zip(node.keys, node.values)}
        if isinstance(node, ast.JoinedStr):
            parts = []
            for val in node.values:
                if isinstance(val, ast.FormattedValue):
                    parts.append(str(self._eval(val.value)))
                else:
                    parts.append(str(self._eval(val)))
            return "".join(parts)
        if isinstance(node, ast.BinOp):
            return _BIN_OPS[type(node.op)](self._eval(node.left), self._eval(node.right))
        if isinstance(node, ast.UnaryOp):
            operand = self._eval(node.operand)
            if isinstance(node.op, ast.Not):
                return not operand
            if isinstance(node.op, ast.USub):
                return -operand
            if isinstance(node.op, ast.UAdd):
                return +operand
        if isinstance(node, ast.BoolOp):
            if isinstance(node.op, ast.And):
                res: Any = True
                for val in node.values:
                    res = self._eval(val)
                    if not res:
                        return res
                return res
            if isinstance(node.op, ast.Or):
                res = False
                for val in node.values:
                    res = self._eval(val)
                    if res:
                        return res
                return res
        if isinstance(node, ast.Compare):
            left = self._eval(node.left)
            for op, comp in zip(node.ops, node.comparators):
                right = self._eval(comp)
                if not _CMP_OPS[type(op)](left, right):
                    return False
                left = right
            return True
        if isinstance(node, ast.IfExp):
            return self._eval(node.body) if self._eval(node.test) else self._eval(node.orelse)
        if isinstance(node, ast.Subscript):
            container = self._eval(node.value)
            if isinstance(node.slice, ast.Slice):
                lower = self._eval(node.slice.lower) if node.slice.lower else None
                upper = self._eval(node.slice.upper) if node.slice.upper else None
                step = self._eval(node.slice.step) if node.slice.step else None
                return container[slice(lower, upper, step)]
            return container[self._eval(node.slice)]
        if isinstance(node, ast.Attribute):
            obj = self._eval(node.value)
            if isinstance(obj, AgentResult) and node.attr in {"ok", "text", "data", "tokens_in", "tokens_out", "cached"}:
                return getattr(obj, node.attr)
            if isinstance(obj, dict) and node.attr in obj:
                return obj[node.attr]
            raise FlowRuntimeError(f"Attribute '{node.attr}' not available on {type(obj).__name__}.")
        if isinstance(node, ast.Call):
            return self._eval_call(node)
        raise FlowRuntimeError(f"Unsupported expression: {type(node).__name__}")

    def _eval_call(self, node: ast.Call) -> Any:
        assert isinstance(node.func, ast.Name)
        fname = node.func.id

        # Special lazy handling for parallel(...) so child calls run concurrently!
        if fname == "parallel":
            return self._exec_parallel(node.args)

        args = [self._eval(a) for a in node.args]
        kwargs = {kw.arg: self._eval(kw.value) for kw in node.keywords if kw.arg is not None}

        if fname == "call":
            if not args:
                raise FlowRuntimeError("call() requires a skill path as first argument.")
            return self._invoke_agent("call", str(args[0]), kwargs)
        if fname == "check":
            if not args:
                raise FlowRuntimeError("check() requires a skill path as first argument.")
            criteria = kwargs.pop("criteria", None)
            if criteria is None and len(args) >= 2:
                criteria = str(args[1])
            return self._invoke_agent("check", str(args[0]), kwargs, criteria=criteria)
        if fname == "use":
            if not args:
                raise FlowRuntimeError("use() requires a rule path.")
            resolved = self.tree.resolve_rule(str(args[0]), relative_to=self._current_flow_path)
            if not resolved:
                raise FlowRuntimeError(f"Rule file not found for use('{args[0]}').")
            if resolved not in self.extra_rules:
                self.extra_rules.append(resolved)
                self._advance_digest("use", str(resolved))
            self._emit(f"[rule] Attached rule: {resolved.name}")
            return True
        if fname == "input":
            if not args:
                raise FlowRuntimeError("input() requires a variable name.")
            key = str(args[0])
            default = args[1] if len(args) >= 2 else kwargs.get("default")
            return self.inputs.get(key, default)
        if fname == "log":
            msg = " ".join(str(a) for a in args)
            self._emit(f"[flow] {msg}")
            return msg
        if fname == "gate":
            prompt = str(args[0]) if args else "Approve to continue?"
            return self._exec_gate(prompt)
        if fname == "shell":
            if not self.allow_shell:
                raise FlowRuntimeError("shell() is disabled by default. Pass --allow-shell to enable.")
            assert self._report is not None
            cmd = str(args[0])
            self._step_counter += 1
            step_key = f"step_{self._step_counter}:shell"
            fp = hashlib.sha256(
                json.dumps(
                    ["shell", cmd, str(self.workspace_root), self._is_simulated(), self._execution_digest],
                    sort_keys=True,
                ).encode("utf-8")
            ).hexdigest()[:24]

            if self._is_dry_run():
                self._emit(f"[dry-run] Would run shell: {cmd}")
                self._advance_digest(step_key, fp, True, f"[dry-run] shell: {cmd}")
                return AgentResult(
                    ok=True,
                    text=f"[dry-run] shell: {cmd}",
                    data={"simulated": True, "command": cmd},
                    usage_source="simulated",
                )

            if step_key in self._checkpoints:
                saved_entry = self._checkpoints[step_key]
                saved_sim = bool(saved_entry.get("simulated", self._is_simulated()))
                if saved_entry.get("fingerprint") == fp and saved_sim == self._is_simulated():
                    cached_res = AgentResult.from_dict(saved_entry)
                    self._report.cached_replays += 1
                    self._emit(f"[resume:0-tok] Replayed shell('{cmd}') from checkpoint")
                    self._advance_digest(step_key, fp, cached_res.ok, cached_res.text)
                    return cached_res
                self._emit(f"[resume:invalidated] Checkpoint for shell('{cmd}') invalidated; re-executing.")
                self._checkpoints.pop(step_key, None)

            proc = subprocess.run(
                cmd,
                shell=True,
                cwd=str(self.workspace_root),
                capture_output=True,
                text=True,
                check=False,
            )
            res = AgentResult(
                ok=proc.returncode == 0,
                text=(proc.stdout or proc.stderr or "").strip(),
                data={"returncode": proc.returncode, "command": cmd},
                usage_source="estimated",
            )
            entry = res.to_dict()
            entry["fingerprint"] = fp
            entry["simulated"] = self._is_simulated()
            self._checkpoints[step_key] = entry
            self._advance_digest(step_key, fp, res.ok, res.text)
            self._save_state()
            return res
        if fname == "run_flow":
            if not args:
                raise FlowRuntimeError("run_flow() requires a .flow path.")
            sub_path = self.tree.resolve_flow(str(args[0]), relative_to=self._current_flow_path)
            if not sub_path:
                raise FlowRuntimeError(f"Sub-flow not found: '{args[0]}'")
            assert self._report is not None
            self._subflow_counter += 1
            remaining_calls = (
                None
                if self.max_calls is None
                else max(0, self.max_calls - self._report.agent_calls)
            )
            remaining_tokens = (
                None
                if self.max_tokens is None
                else max(0, self.max_tokens - self._total_tokens_used())
            )
            sub_runner = FlowRunner(
                tree=self.tree,
                adapter=self.adapter,
                inputs={**self.inputs, **kwargs},
                auto_approve=self.auto_approve,
                allow_shell=self.allow_shell,
                max_loop_iters=self.max_loop_iters or 50,
                max_calls=remaining_calls,
                max_tokens=remaining_tokens,
                continuous=self.continuous,
                state_dir=self.state_dir,
                run_id=f"{self.run_id}_sub{self._subflow_counter}_{sub_path.stem}",
                resume=self.resume,
                allow_stale_resume=self.allow_stale_resume,
                parallel_policy=self.parallel_policy,
                workspace_root=self.workspace_root,
                gate_handler=self.gate_handler,
                verbose=self.verbose,
            )
            sub_report = sub_runner.run(sub_path)
            self._report.control_ops += sub_report.control_ops
            self._report.agent_calls += sub_report.agent_calls
            self._report.cached_replays += sub_report.cached_replays
            self._report.tokens_in += sub_report.tokens_in
            self._report.tokens_out += sub_report.tokens_out
            self._report.thinking_tokens += sub_report.thinking_tokens
            self._report.cache_read_tokens += sub_report.cache_read_tokens
            self._report.cache_write_tokens += sub_report.cache_write_tokens
            if sub_report.agent_calls > 0:
                self._record_usage_source(sub_report.usage_source)
            self._advance_digest("run_flow", str(sub_path), sub_report.return_value)
            return sub_report.return_value

        # Pure helper functions (0 tokens)
        helpers = {
            "range": range,
            "len": len,
            "str": str,
            "int": int,
            "float": float,
            "bool": bool,
            "min": min,
            "max": max,
            "abs": abs,
            "round": round,
            "lower": lambda s: str(s).lower(),
            "upper": lambda s: str(s).upper(),
            "strip": lambda s: str(s).strip(),
            "contains": lambda haystack, needle: str(needle) in str(haystack),
            "join": lambda sep, items: str(sep).join(str(x) for x in items),
            "split": lambda s, sep=None: str(s).split(sep),
            "get": lambda d, k, default=None: d.get(k, default) if isinstance(d, dict) else default,
        }
        return helpers[fname](*args, **kwargs)

    def _total_tokens_used(self) -> int:
        assert self._report is not None
        return (
            self._report.tokens_in
            + self._report.tokens_out
            + self._report.thinking_tokens
            + self._report.cache_read_tokens
            + self._report.cache_write_tokens
        )

    def _record_usage_source(self, source: str) -> None:
        assert self._report is not None
        if source == "mixed":
            self._usage_sources.update({"api", "estimated"})
        else:
            self._usage_sources.add(source)
        if len(self._usage_sources) > 1:
            self._report.usage_source = "mixed"
        elif len(self._usage_sources) == 1:
            self._report.usage_source = next(iter(self._usage_sources))

    def _resolve_adapter(self, adapter_override: Optional[str]) -> BaseAdapter:
        """Select per-step adapter while keeping mock/dry-run simulation safe and propagating json_usage."""
        if not adapter_override or self.adapter.name in {"mock", "dry-run"}:
            return self.adapter
        if adapter_override not in self._adapter_cache:
            self._adapter_cache[adapter_override] = build_adapter(
                adapter_override,
                timeout=getattr(self.adapter, "timeout", 300),
                json_usage=getattr(self.adapter, "json_usage", False),
            )
        return self._adapter_cache[adapter_override]

    def _check_budget(self, upcoming_calls: int = 1) -> None:
        assert self._report is not None
        if self.max_calls is not None and (self._report.agent_calls + upcoming_calls) > self.max_calls:
            self._save_state()
            raise BudgetExceededError(
                f"Safety cap reached: max_calls={self.max_calls} (executed {self._report.agent_calls}). "
                f"Checkpoint saved to {self._report.state_file}. "
                "Resume with a higher --max-calls or pass --continuous for explicit continuous loops."
            )
        total_tokens = self._total_tokens_used()
        if self.max_tokens is not None and total_tokens >= self.max_tokens:
            self._save_state()
            raise BudgetExceededError(
                f"Safety cap reached: max_tokens={self.max_tokens} (used {total_tokens:,}). "
                f"Checkpoint saved to {self._report.state_file}. "
                "Resume with a higher --max-tokens or pass --continuous."
            )

    def _prepare_request(
        self, kind: str, skill_ref: str, inputs: Dict[str, Any], criteria: Optional[str] = None
    ) -> AgentRequest:
        resolved = self.tree.resolve_skill(skill_ref, relative_to=self._current_flow_path)
        if not resolved:
            raise FlowRuntimeError(f"Skill not found: '{skill_ref}'")
        skill_content = resolved.read_text(encoding="utf-8")

        rule_paths = list(self.tree.get_inherited_rules(resolved))
        for extra in self.extra_rules:
            resolved_extra = ensure_within_roots(extra, self.tree.allowed_roots, label="extra rule")
            if resolved_extra not in [p.resolve() for p in rule_paths]:
                rule_paths.append(resolved_extra)

        rules = [(p, p.read_text(encoding="utf-8")) for p in rule_paths if p.is_file()]

        # Extract reserved routing kwargs without mutating caller dict
        payload_inputs = dict(inputs)
        step_adapter = payload_inputs.pop("adapter", None)
        step_model = payload_inputs.pop("model", None)
        step_tier = payload_inputs.pop("tier", None)
        step_effort = payload_inputs.pop("effort", None)
        step_cwd_raw = payload_inputs.pop("cwd", None)

        step_cwd: Optional[Path] = None
        if step_cwd_raw is not None:
            raw_path = Path(str(step_cwd_raw))
            cand_cwd = raw_path if raw_path.is_absolute() else (self.workspace_root / raw_path)
            step_cwd = ensure_within_roots(
                cand_cwd,
                (self.workspace_root, *self.tree.allowed_roots),
                label="step cwd",
            )
            if not step_cwd.is_dir():
                raise FlowRuntimeError(f"Step cwd does not exist or is not a directory: '{step_cwd}'")

        serializable_inputs = {
            k: (v.text if isinstance(v, AgentResult) else v) for k, v in payload_inputs.items()
        }
        return AgentRequest(
            kind=kind,
            skill_ref=skill_ref,
            skill_path=resolved,
            skill_content=skill_content,
            rules=rules,
            inputs=serializable_inputs,
            criteria=criteria,
            adapter=str(step_adapter) if step_adapter else None,
            model=str(step_model) if step_model else None,
            tier=str(step_tier) if step_tier else None,
            effort=str(step_effort) if step_effort else None,
            cwd=step_cwd,
        )

    def _step_fingerprint_for_request(
        self, req: AgentRequest, active_adapter: BaseAdapter, base_digest: str
    ) -> str:
        payload = {
            "kind": req.kind,
            "skill_ref": req.skill_ref,
            "skill_path": req.skill_path.resolve().as_posix(),
            "skill_sha256": _sha256_text(req.skill_content),
            "rules": [(p.name, _sha256_text(txt)) for p, txt in req.rules],
            "inputs": _digest_value(req.inputs),
            "criteria": req.criteria,
            "adapter": active_adapter.name,
            "model": resolve_model(active_adapter.name, model=req.model, tier=req.tier),
            "effort": req.effort,
            "cwd": str(req.cwd.resolve()) if req.cwd is not None else "",
            "simulated": self._is_simulated(),
            "upstream_digest": base_digest,
        }
        return hashlib.sha256(
            json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
        ).hexdigest()[:24]

    def _record_step_result(
        self, step_key: str, res: AgentResult, fingerprint: str
    ) -> None:
        assert self._report is not None
        self._report.agent_calls += 1
        self._report.tokens_in += res.tokens_in
        self._report.tokens_out += res.tokens_out
        self._report.thinking_tokens += res.thinking_tokens
        self._report.cache_read_tokens += res.cache_read_tokens
        self._report.cache_write_tokens += res.cache_write_tokens
        self._record_usage_source(res.usage_source)
        entry = res.to_dict()
        entry["fingerprint"] = fingerprint
        entry["simulated"] = self._is_simulated()
        self._checkpoints[step_key] = entry
        self._save_state()

    def _invoke_agent(
        self, kind: str, skill_ref: str, inputs: Dict[str, Any], criteria: Optional[str] = None
    ) -> AgentResult:
        assert self._report is not None
        self._step_counter += 1
        step_key = f"step_{self._step_counter}:{kind}:{skill_ref}"

        req = self._prepare_request(kind, skill_ref, inputs, criteria=criteria)
        active_adapter = self._resolve_adapter(req.adapter)
        fp = self._step_fingerprint_for_request(req, active_adapter, self._execution_digest)

        if step_key in self._checkpoints:
            saved_entry = self._checkpoints[step_key]
            saved_sim = bool(saved_entry.get("simulated", self._is_simulated()))
            if saved_entry.get("fingerprint") == fp and saved_sim == self._is_simulated():
                cached_res = AgentResult.from_dict(saved_entry)
                self._report.cached_replays += 1
                self._emit(f"[resume:0-tok] Replayed {kind}('{skill_ref}') from checkpoint")
                self._advance_digest(step_key, fp, cached_res.ok, cached_res.text)
                return cached_res
            self._emit(
                f"[resume:invalidated] Checkpoint for {kind}('{skill_ref}') invalidated "
                "(inputs/skill/rules/context changed); re-executing."
            )
            self._checkpoints.pop(step_key, None)

        self._check_budget(upcoming_calls=1)
        route_info = f" tier={req.tier}" if req.tier else (f" model={req.model}" if req.model else "")
        self._emit(f"[{active_adapter.name}{route_info}] {kind}('{skill_ref}') (+{len(req.rules)} inherited rule(s))")
        result = active_adapter.invoke(req)

        self._record_step_result(step_key, result, fp)
        self._advance_digest(step_key, fp, result.ok, result.text)
        return result

    def _exec_parallel(self, arg_nodes: List[ast.expr]) -> List[Any]:
        """Execute multiple call()/check() expressions with partial-success preservation and write guards."""
        assert self._report is not None
        base_digest = self._execution_digest
        specs = []
        for idx, expr in enumerate(arg_nodes):
            if not isinstance(expr, ast.Call) or not isinstance(expr.func, ast.Name):
                raise FlowRuntimeError("parallel() only accepts call() or check() expressions.")
            fname = expr.func.id
            if fname not in {"call", "check"}:
                raise FlowRuntimeError(f"parallel() does not support {fname}(). Use call() or check().")
            args = [self._eval(a) for a in expr.args]
            kwargs = {kw.arg: self._eval(kw.value) for kw in expr.keywords if kw.arg is not None}
            skill_ref = str(args[0])
            criteria = kwargs.pop("criteria", None) if fname == "check" else None
            self._step_counter += 1
            step_key = f"step_{self._step_counter}:parallel_{idx}:{fname}:{skill_ref}"
            req = self._prepare_request(fname, skill_ref, kwargs, criteria=criteria)
            active_adapter = self._resolve_adapter(req.adapter)
            fp = self._step_fingerprint_for_request(req, active_adapter, base_digest)
            specs.append((idx, step_key, fname, skill_ref, req, active_adapter, fp))

        results: List[Optional[AgentResult]] = [None] * len(specs)
        to_run = []
        for idx, step_key, fname, skill_ref, req, active_adapter, fp in specs:
            if step_key in self._checkpoints:
                saved_entry = self._checkpoints[step_key]
                saved_sim = bool(saved_entry.get("simulated", self._is_simulated()))
                if saved_entry.get("fingerprint") == fp and saved_sim == self._is_simulated():
                    results[idx] = AgentResult.from_dict(saved_entry)
                    self._report.cached_replays += 1
                    self._emit(f"[resume:0-tok] Replayed parallel {fname}('{skill_ref}') from checkpoint")
                    continue
                self._emit(
                    f"[resume:invalidated] Checkpoint for parallel {fname}('{skill_ref}') invalidated; re-executing."
                )
                self._checkpoints.pop(step_key, None)
            to_run.append((idx, step_key, fname, skill_ref, req, active_adapter, fp))

        if to_run:
            self._check_budget(upcoming_calls=len(to_run))
            live_call_cwds: Dict[Path, int] = {}
            if not self._is_simulated():
                for _, _, fname, _, req, _, _ in to_run:
                    if fname == "call":
                        eff_cwd = (req.cwd or self.workspace_root).resolve()
                        live_call_cwds[eff_cwd] = live_call_cwds.get(eff_cwd, 0) + 1
            shared_cwds = [p for p, count in live_call_cwds.items() if count > 1]

            failures: List[tuple[int, str, str, Exception]] = []
            succeeded_count = 0

            if shared_cwds and self.parallel_policy == "fail":
                raise FlowRuntimeError(
                    f"Refusing concurrent live call() steps sharing working directory '{shared_cwds[0]}'. "
                    "Pass distinct cwd=... per call, --parallel-policy serialize, or --allow-concurrent-writes."
                )

            if shared_cwds and self.parallel_policy == "serialize":
                self._emit(
                    f"[parallel:safe] {len(to_run)} live call() step(s) share cwd '{shared_cwds[0]}'; "
                    "running sequentially to prevent concurrent file overwrites "
                    "(pass distinct cwd=... per call or --allow-concurrent-writes to run concurrently)."
                )
                for idx, step_key, _fname, skill_ref, req, active_adapter, fp in to_run:
                    try:
                        res = active_adapter.invoke(req)
                    except Exception as exc:
                        failures.append((idx, step_key, skill_ref, exc))
                        break
                    results[idx] = res
                    succeeded_count += 1
                    self._record_step_result(step_key, res, fp)
            else:
                self._emit(f"[parallel] Running {len(to_run)} agent call(s) concurrently...")
                with ThreadPoolExecutor(max_workers=len(to_run)) as pool:
                    futures = {
                        pool.submit(active_adapter.invoke, req): (idx, step_key, skill_ref, fp)
                        for idx, step_key, _, skill_ref, req, active_adapter, fp in to_run
                    }
                    for fut in as_completed(futures):
                        idx, step_key, skill_ref, fp = futures[fut]
                        try:
                            res = fut.result()
                        except Exception as exc:
                            failures.append((idx, step_key, skill_ref, exc))
                            continue
                        results[idx] = res
                        succeeded_count += 1
                        self._record_step_result(step_key, res, fp)

            if failures:
                failures.sort(key=lambda item: item[0])
                _idx, _skey, _sref, first_exc = failures[0]
                if isinstance(first_exc, AdapterExecutionError):
                    raise AdapterExecutionError(
                        f"{first_exc} ({succeeded_count} sibling parallel step(s) succeeded and were checkpointed for --resume)",
                        returncode=first_exc.returncode,
                        stderr=first_exc.stderr,
                    ) from first_exc
                raise first_exc

        for idx, step_key, _fname, _skill_ref, _req, _adapter, fp in specs:
            res = results[idx]
            assert res is not None
            self._advance_digest(step_key, fp, res.ok, res.text)
        self._save_state()
        return results

    def _exec_gate(self, prompt: str) -> bool:
        self._step_counter += 1
        step_key = f"step_{self._step_counter}:gate"
        fp = hashlib.sha256(
            json.dumps(
                ["gate", prompt, self._flow_sha256, self._is_simulated(), self._execution_digest],
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()[:24]

        if self._is_dry_run():
            self._emit(f"[dry-run:gate] Simulated approval: {prompt} (no checkpoint written)")
            self._advance_digest(step_key, fp, True)
            return True

        if step_key in self._checkpoints:
            saved_entry = self._checkpoints[step_key]
            saved_sim = bool(saved_entry.get("simulated", self._is_simulated()))
            if saved_entry.get("fingerprint") == fp and saved_sim == self._is_simulated():
                approved = bool(saved_entry.get("ok", False))
                self._emit(f"[resume:0-tok] Replayed gate -> {'approved' if approved else 'rejected'}")
                self._advance_digest(step_key, fp, approved)
                return approved
            self._emit(
                "[resume:invalidated] Prior gate approval invalidated (prompt or upstream state changed); "
                "re-requesting approval."
            )
            self._checkpoints.pop(step_key, None)

        if self.gate_handler is not None:
            approved = bool(self.gate_handler(prompt))
        elif self.auto_approve:
            self._emit(f"[gate:auto-approved] {prompt}")
            approved = True
        else:
            try:
                answer = input(f"\n[ArborFlow Gate] {prompt} [y/N]: ").strip().lower()
                approved = answer in {"y", "yes", "o", "oui"}
            except EOFError:
                self._emit("[gate:rejected] Non-interactive stdin (EOF); rejecting gate.")
                approved = False

        self._checkpoints[step_key] = {
            "ok": approved,
            "text": prompt,
            "fingerprint": fp,
            "simulated": self._is_simulated(),
        }
        self._advance_digest(step_key, fp, approved)
        self._save_state()
        return approved
