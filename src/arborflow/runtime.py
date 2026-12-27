"""0-token deterministic workflow runtime with checkpointing and crash resume."""

from __future__ import annotations

import ast
import hashlib
import json
import operator
import subprocess
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from arborflow.adapters import AgentRequest, AgentResult, BaseAdapter, build_adapter
from arborflow.dsl import parse_flow
from arborflow.tree import SkillTree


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
        max_tokens: Optional[int] = 500000,
        continuous: bool = False,
        state_dir: Optional[Path] = None,
        run_id: Optional[str] = None,
        resume: bool = False,
        gate_handler: Optional[Callable[[str], bool]] = None,
        verbose: bool = True,
    ):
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
        self._report: Optional[RunReport] = None

    def run(self, flow_path: Path) -> RunReport:
        flow_path = flow_path.resolve()
        self._current_flow_path = flow_path
        source = flow_path.read_text(encoding="utf-8")
        self._flow_sha256 = hashlib.sha256(source.encode("utf-8")).hexdigest()[:12]
        inspection = parse_flow(source, path=flow_path)

        state_file = self.state_dir / f"{self.run_id}.json"
        self._report = RunReport(
            run_id=self.run_id,
            flow_path=flow_path,
            adapter=self.adapter.name,
            state_file=state_file,
        )

        if self.resume and state_file.is_file():
            saved = json.loads(state_file.read_text(encoding="utf-8"))
            saved_hash = saved.get("flow_sha256")
            if saved_hash and saved_hash != self._flow_sha256:
                self._emit(
                    f"[warn] '{flow_path.name}' changed since checkpoint (was {saved_hash}, now {self._flow_sha256}). "
                    "Positional step keys may shift."
                )
            self._checkpoints = dict(saved.get("checkpoints", {}))

        try:
            self._exec_block(inspection.tree.body)
        except _ReturnSignal as ret:
            self._report.return_value = ret.value

        self._save_state()
        return self._report

    def _save_state(self) -> None:
        if not self._report or not self._report.state_file:
            return
        self._report.state_file.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "run_id": self.run_id,
            "flow": str(self._current_flow_path),
            "flow_sha256": self._flow_sha256,
            "adapter": self.adapter.name,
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
            },
        }
        self._report.state_file.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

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
            resolved = self.tree.resolve_skill(str(args[0]), relative_to=self._current_flow_path)
            if not resolved:
                raise FlowRuntimeError(f"Rule file not found for use('{args[0]}').")
            if resolved not in self.extra_rules:
                self.extra_rules.append(resolved)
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
            cmd = str(args[0])
            proc = subprocess.run(cmd, shell=True, capture_output=True, text=True, check=False)
            return AgentResult(
                ok=proc.returncode == 0,
                text=(proc.stdout or proc.stderr or "").strip(),
                data={"returncode": proc.returncode},
            )
        if fname == "run_flow":
            if not args:
                raise FlowRuntimeError("run_flow() requires a .flow path.")
            sub_path = self.tree.resolve_skill(str(args[0]), relative_to=self._current_flow_path)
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
            if extra.resolve() not in [p.resolve() for p in rule_paths]:
                rule_paths.append(extra)

        rules = [(p, p.read_text(encoding="utf-8")) for p in rule_paths if p.is_file()]

        # Extract reserved routing kwargs without mutating caller dict
        payload_inputs = dict(inputs)
        step_adapter = payload_inputs.pop("adapter", None)
        step_model = payload_inputs.pop("model", None)
        step_tier = payload_inputs.pop("tier", None)
        step_effort = payload_inputs.pop("effort", None)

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
        )

    def _invoke_agent(
        self, kind: str, skill_ref: str, inputs: Dict[str, Any], criteria: Optional[str] = None
    ) -> AgentResult:
        assert self._report is not None
        self._step_counter += 1
        step_key = f"step_{self._step_counter}:{kind}:{skill_ref}"

        if step_key in self._checkpoints:
            cached_res = AgentResult.from_dict(self._checkpoints[step_key])
            self._report.cached_replays += 1
            self._emit(f"[resume:0-tok] Replayed {kind}('{skill_ref}') from checkpoint")
            return cached_res

        self._check_budget(upcoming_calls=1)
        req = self._prepare_request(kind, skill_ref, inputs, criteria=criteria)
        active_adapter = self._resolve_adapter(req.adapter)
        route_info = f" tier={req.tier}" if req.tier else (f" model={req.model}" if req.model else "")
        self._emit(f"[{active_adapter.name}{route_info}] {kind}('{skill_ref}') (+{len(req.rules)} inherited rule(s))")
        result = active_adapter.invoke(req)

        self._report.agent_calls += 1
        self._report.tokens_in += result.tokens_in
        self._report.tokens_out += result.tokens_out
        self._report.thinking_tokens += result.thinking_tokens
        self._report.cache_read_tokens += result.cache_read_tokens
        self._report.cache_write_tokens += result.cache_write_tokens
        self._record_usage_source(result.usage_source)
        self._checkpoints[step_key] = result.to_dict()
        self._save_state()
        return result

    def _exec_parallel(self, arg_nodes: List[ast.expr]) -> List[Any]:
        """Execute multiple call()/check() expressions concurrently with ThreadPoolExecutor."""
        assert self._report is not None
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
            specs.append((step_key, fname, skill_ref, kwargs, criteria))

        results: List[Optional[AgentResult]] = [None] * len(specs)
        to_run = []
        for idx, (step_key, fname, skill_ref, kwargs, criteria) in enumerate(specs):
            if step_key in self._checkpoints:
                results[idx] = AgentResult.from_dict(self._checkpoints[step_key])
                self._report.cached_replays += 1
                self._emit(f"[resume:0-tok] Replayed parallel {fname}('{skill_ref}') from checkpoint")
            else:
                req = self._prepare_request(fname, skill_ref, kwargs, criteria=criteria)
                to_run.append((idx, step_key, fname, skill_ref, req))

        if to_run:
            self._check_budget(upcoming_calls=len(to_run))
            self._emit(f"[parallel] Running {len(to_run)} agent call(s) concurrently...")
            with ThreadPoolExecutor(max_workers=len(to_run)) as pool:
                futures = {
                    pool.submit(self._resolve_adapter(req.adapter).invoke, req): (idx, step_key)
                    for idx, step_key, _, _, req in to_run
                }
                for fut, (idx, step_key) in futures.items():
                    res = fut.result()
                    results[idx] = res
                    self._report.agent_calls += 1
                    self._report.tokens_in += res.tokens_in
                    self._report.tokens_out += res.tokens_out
                    self._report.thinking_tokens += res.thinking_tokens
                    self._report.cache_read_tokens += res.cache_read_tokens
                    self._report.cache_write_tokens += res.cache_write_tokens
                    self._record_usage_source(res.usage_source)
                    self._checkpoints[step_key] = res.to_dict()
            self._save_state()

        return results

    def _exec_gate(self, prompt: str) -> bool:
        self._step_counter += 1
        step_key = f"step_{self._step_counter}:gate"
        if step_key in self._checkpoints:
            approved = bool(self._checkpoints[step_key].get("ok", True))
            self._emit(f"[resume:0-tok] Replayed gate -> {'approved' if approved else 'rejected'}")
            return approved

        if self.gate_handler is not None:
            approved = bool(self.gate_handler(prompt))
        elif self.auto_approve or self.adapter.name in {"dry-run", "mock"}:
            self._emit(f"[gate:auto-approved] {prompt}")
            approved = True
        else:
            answer = input(f"\n[ArborFlow Gate] {prompt} [y/N]: ").strip().lower()
            approved = answer in {"y", "yes", "o", "oui"}

        self._checkpoints[step_key] = {"ok": approved, "text": prompt}
        self._save_state()
        return approved
