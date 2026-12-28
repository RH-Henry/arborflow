"""Agent CLI adapters (mock, dry-run, claude, codex, gemini, custom shell command)."""

from __future__ import annotations

import json
import re
import shlex
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from arborflow.tree import estimate_tokens


def parse_check_verdict(output: str) -> tuple[bool, str]:
    """Parse AI check() output fail-closed: only an explicit leading PASS returns True."""
    if not output or not output.strip():
        return False, "unparsed_fail_closed"
    for line in output.splitlines():
        cleaned = line.strip()
        if not cleaned:
            continue
        # Strip light markdown wrappers around the verdict word (e.g. **PASS**: or `PASS`)
        cleaned = cleaned.lstrip("#*_` \t")
        # Remove closing emphasis right after the leading token (e.g. **PASS**: ok -> PASS: ok)
        cleaned = re.sub(r"^(PASS|FAIL)[*_`]+", r"\1", cleaned, flags=re.IGNORECASE)
        upper = cleaned.upper()
        if re.match(r"^PASS(?:\s*[:\-–—]|\s|$)", upper):
            return True, "pass"
        if re.match(r"^FAIL(?:\s*[:\-–—]|\s|$)", upper):
            return False, "fail"
        return False, "unparsed_fail_closed"
    return False, "unparsed_fail_closed"


TIER_MODELS: Dict[str, Dict[str, str]] = {
    "claude": {"fast": "haiku", "balanced": "sonnet", "pro": "opus"},
    "codex": {"fast": "gpt-5-mini", "balanced": "gpt-5-codex", "pro": "gpt-5.2-codex"},
    "gemini": {"fast": "gemini-2.5-flash-lite", "balanced": "gemini-2.5-flash", "pro": "gemini-2.5-pro"},
}


def resolve_model(adapter_name: str, model: Optional[str] = None, tier: Optional[str] = None) -> Optional[str]:
    """Resolve an explicit model name or portable tier ('fast'|'balanced'|'pro') for an adapter."""
    if model:
        return model
    if tier:
        key = tier.strip().lower()
        mapping = TIER_MODELS.get(adapter_name, {})
        if key in mapping:
            return mapping[key]
        return key
    return None


@dataclass
class AgentRequest:
    kind: str  # "call" or "check"
    skill_ref: str
    skill_path: Path
    skill_content: str
    rules: List[tuple[Path, str]]
    inputs: Dict[str, Any]
    criteria: Optional[str] = None
    adapter: Optional[str] = None
    model: Optional[str] = None
    tier: Optional[str] = None
    effort: Optional[str] = None
    cwd: Optional[Path] = None

    def render_prompt(self) -> str:
        sections: List[str] = []
        if self.rules:
            rule_blocks = []
            for rpath, rtext in self.rules:
                rule_blocks.append(f"### Rule: {rpath.name}\n{rtext.strip()}")
            sections.append("## PERMANENT RULES (ALWAYS APPLY)\n\n" + "\n\n".join(rule_blocks))

        sections.append(f"## ACTIVE SKILL: {self.skill_ref}\n\n{self.skill_content.strip()}")

        if self.inputs:
            formatted = json.dumps(self.inputs, indent=2, ensure_ascii=False, default=str)
            sections.append(f"## INPUTS\n\n```json\n{formatted}\n```")

        if self.kind == "check":
            sections.append(
                "## VERIFICATION TASK\n\n"
                f"Criteria: {self.criteria or 'Verify the output meets the skill requirements.'}\n\n"
                "Start your response with exactly 'PASS' or 'FAIL' as the first word on the first line "
                "(any other format is treated as FAIL), followed by concise reasoning."
            )
        else:
            sections.append(
                "## EXECUTION TASK\n\n"
                "Follow ONLY the active skill and permanent rules above using the provided inputs. "
                "Return a clear, concise output."
            )

        return "\n\n---\n\n".join(sections)


class AdapterExecutionError(RuntimeError):
    """Raised when an external agent CLI crashes, times out, or exits non-zero (never checkpointed)."""

    def __init__(self, message: str, returncode: Optional[int] = None, stderr: str = ""):
        super().__init__(message)
        self.returncode = returncode
        self.stderr = stderr


@dataclass
class AgentResult:
    ok: bool
    text: str
    data: Dict[str, Any] = field(default_factory=dict)
    tokens_in: int = 0
    tokens_out: int = 0
    thinking_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    usage_source: str = "estimated"  # "api" or "estimated"
    cached: bool = False

    def __bool__(self) -> bool:
        return self.ok

    def __str__(self) -> str:
        return self.text

    def __getitem__(self, key: str) -> Any:
        if key in self.data:
            return self.data[key]
        if key == "text":
            return self.text
        if key == "ok":
            return self.ok
        raise KeyError(key)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "text": self.text,
            "data": self.data,
            "tokens_in": self.tokens_in,
            "tokens_out": self.tokens_out,
            "thinking_tokens": self.thinking_tokens,
            "cache_read_tokens": self.cache_read_tokens,
            "cache_write_tokens": self.cache_write_tokens,
            "usage_source": self.usage_source,
            "cached": self.cached,
        }

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "AgentResult":
        return cls(
            ok=bool(raw.get("ok", True)),
            text=str(raw.get("text", "")),
            data=dict(raw.get("data", {})),
            tokens_in=int(raw.get("tokens_in", 0)),
            tokens_out=int(raw.get("tokens_out", 0)),
            thinking_tokens=int(raw.get("thinking_tokens", 0)),
            cache_read_tokens=int(raw.get("cache_read_tokens", 0)),
            cache_write_tokens=int(raw.get("cache_write_tokens", 0)),
            usage_source=str(raw.get("usage_source", "estimated")),
            cached=True,
        )


class BaseAdapter:
    name: str = "base"

    def invoke(self, req: AgentRequest) -> AgentResult:
        raise NotImplementedError


class DryRunAdapter(BaseAdapter):
    name = "dry-run"

    def invoke(self, req: AgentRequest) -> AgentResult:
        prompt = req.render_prompt()
        t_in = estimate_tokens(prompt)
        target_adapter = req.adapter or self.name
        resolved_model = resolve_model(target_adapter, model=req.model, tier=req.tier)
        model_tag = f", model={resolved_model}" if resolved_model else ""
        summary = (
            f"[dry-run] Would invoke '{req.skill_ref}' via {target_adapter}{model_tag} "
            f"({t_in} input tokens, {len(req.rules)} inherited rule(s))"
        )
        return AgentResult(
            ok=True,
            text=summary,
            data={
                "skill": req.skill_ref,
                "adapter": target_adapter,
                "model": resolved_model,
                "simulated": True,
            },
            tokens_in=0,
            tokens_out=0,
            usage_source="simulated",
        )


class MockAdapter(BaseAdapter):
    """Deterministic zero-cost adapter for local testing and demos."""

    name = "mock"

    def __init__(self, script: Optional[Dict[str, Any]] = None):
        self.script = script or {}
        self.call_counts: Dict[str, int] = {}

    def invoke(self, req: AgentRequest) -> AgentResult:
        prompt = req.render_prompt()
        t_in = estimate_tokens(prompt)
        key = f"{req.kind}:{req.skill_ref}"
        count = self.call_counts.get(key, 0) + 1
        self.call_counts[key] = count
        target_adapter = req.adapter or self.name
        resolved_model = resolve_model(target_adapter, model=req.model, tier=req.tier)

        # Allow scripted responses (list of responses or single value)
        if key in self.script or req.skill_ref in self.script:
            entry = self.script.get(key, self.script.get(req.skill_ref))
            if isinstance(entry, list):
                chosen = entry[min(count - 1, len(entry) - 1)]
            else:
                chosen = entry
            if isinstance(chosen, dict):
                text = str(chosen.get("text", "OK"))
                ok = bool(chosen.get("ok", True))
                data = dict(chosen.get("data", {}))
            elif isinstance(chosen, bool):
                ok = chosen
                text = "PASS: mock check passed" if ok else "FAIL: mock check failed"
                data = {}
            else:
                text = str(chosen)
                data = {}
                if req.kind == "check":
                    ok, verdict_status = parse_check_verdict(text)
                    data["verdict_status"] = verdict_status
                else:
                    ok = not text.upper().startswith("FAIL")
            data.setdefault("model", resolved_model)
            data.setdefault("adapter", target_adapter)
            return AgentResult(ok=ok, text=text, data=data, tokens_in=t_in, tokens_out=estimate_tokens(text))

        if req.kind == "check":
            text = f"PASS: Verified '{req.skill_ref}' against criteria ({req.criteria or 'default'})"
            return AgentResult(
                ok=True,
                text=text,
                data={"attempt": count, "model": resolved_model, "adapter": target_adapter},
                tokens_in=t_in,
                tokens_out=estimate_tokens(text),
            )

        text = f"[mock:{req.skill_ref}] Completed with inputs={list(req.inputs.keys())}"
        return AgentResult(
            ok=True,
            text=text,
            data={"skill": req.skill_ref, "inputs": req.inputs, "attempt": count, "model": resolved_model, "adapter": target_adapter},
            tokens_in=t_in,
            tokens_out=estimate_tokens(text),
        )


CLI_PRESETS: Dict[str, List[str]] = {
    "claude": ["claude", "-p"],
    "codex": ["codex", "exec"],
    "gemini": ["gemini", "-p"],
}


class CLIAdapter(BaseAdapter):
    """Invokes an external agent CLI (claude, codex, gemini, or custom command)."""

    def __init__(
        self,
        name: str,
        command: Optional[List[str]] = None,
        timeout: int = 300,
        json_usage: bool = False,
    ):
        self.name = name
        self.command = command or CLI_PRESETS.get(name)
        if not self.command:
            raise ValueError(f"Unknown CLI adapter '{name}'. Use claude, codex, gemini, or --cmd.")
        self.timeout = timeout
        self.json_usage = json_usage

    def build_command(self, req: AgentRequest, prompt: str) -> List[str]:
        base = list(self.command)
        resolved_model = resolve_model(self.name, model=req.model, tier=req.tier)

        if self.name == "claude":
            if resolved_model:
                base.extend(["--model", resolved_model])
            if req.effort:
                base.extend(["--effort", req.effort])
            if self.json_usage and "--output-format" not in base:
                base.extend(["--output-format", "json"])
        elif self.name == "codex":
            if resolved_model:
                base.extend(["--model", resolved_model])
            if req.cwd is not None and "-C" not in base:
                base.extend(["-C", str(req.cwd)])
            if self.json_usage and "--json" not in base:
                base.append("--json")
        elif self.name == "gemini":
            if resolved_model:
                # gemini -m <model> -p <prompt>
                base = ["gemini", "-m", resolved_model, "-p"]

        if any("{prompt}" in part for part in base):
            return [part.replace("{prompt}", prompt) for part in base]
        return base + [prompt]

    @staticmethod
    def _parse_json_payload(raw_output: str) -> tuple[str, Dict[str, Any], Optional[Dict[str, int]]]:
        """Extract text, extra dict data, and real API usage counts from JSON or JSONL CLI output."""
        text = raw_output
        parsed_data: Dict[str, Any] = {}
        usage: Optional[Dict[str, int]] = None

        candidates: List[Dict[str, Any]] = []
        stripped = raw_output.strip()
        if stripped.startswith("{") and stripped.endswith("}"):
            try:
                obj = json.loads(stripped)
                if isinstance(obj, dict):
                    candidates.append(obj)
            except json.JSONDecodeError:
                pass
        if not candidates:
            # Handle JSONL streams (e.g. `codex exec --json`)
            for line in stripped.splitlines():
                line = line.strip()
                if line.startswith("{") and line.endswith("}"):
                    try:
                        obj = json.loads(line)
                        if isinstance(obj, dict):
                            candidates.append(obj)
                    except json.JSONDecodeError:
                        continue

        for obj in candidates:
            parsed_data.update(obj)
            if isinstance(obj.get("result"), str):
                text = obj["result"].strip()
            elif isinstance(obj.get("text"), str) and not isinstance(obj.get("result"), str):
                text = obj["text"].strip()
            u = obj.get("usage")
            if isinstance(u, dict) and ("input_tokens" in u or "output_tokens" in u):
                out_details = u.get("output_tokens_details")
                details_reasoning = (
                    int(out_details.get("reasoning_tokens", 0))
                    if isinstance(out_details, dict)
                    else 0
                )
                thinking = int(
                    u.get("thinking_tokens", u.get("reasoning_tokens", details_reasoning))
                )
                if usage is None:
                    usage = {
                        "input_tokens": 0,
                        "output_tokens": 0,
                        "thinking_tokens": 0,
                        "cache_read_tokens": 0,
                        "cache_write_tokens": 0,
                    }
                raw_in = int(u.get("input_tokens", 0))
                if "cache_read_input_tokens" in u:
                    # Anthropic schema: input_tokens excludes cache_read_input_tokens
                    cached_read = int(u.get("cache_read_input_tokens", 0))
                    uncached_in = raw_in
                elif "cached_input_tokens" in u:
                    # OpenAI / Codex schema: input_tokens includes cached_input_tokens
                    cached_read = int(u.get("cached_input_tokens", 0))
                    uncached_in = max(0, raw_in - cached_read)
                else:
                    cached_read = 0
                    uncached_in = raw_in

                usage["input_tokens"] += uncached_in
                usage["output_tokens"] += int(u.get("output_tokens", 0))
                usage["thinking_tokens"] += thinking
                usage["cache_read_tokens"] += cached_read
                usage["cache_write_tokens"] += int(u.get("cache_creation_input_tokens", 0))

        return text, parsed_data, usage

    def invoke(self, req: AgentRequest) -> AgentResult:
        prompt = req.render_prompt()
        t_in = estimate_tokens(prompt)
        cmd = self.build_command(req, prompt)

        try:
            proc = subprocess.run(
                cmd,
                input=None,
                cwd=str(req.cwd) if req.cwd is not None else None,
                capture_output=True,
                text=True,
                timeout=self.timeout,
                check=False,
            )
        except FileNotFoundError as exc:
            raise AdapterExecutionError(
                f"Agent CLI '{cmd[0]}' was not found on PATH. Install it or use --adapter mock / --adapter dry-run."
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise AdapterExecutionError(
                f"Agent CLI '{cmd[0]}' timed out after {self.timeout}s on skill '{req.skill_ref}'."
            ) from exc

        raw_stdout = (proc.stdout or "").strip()
        raw_stderr = (proc.stderr or "").strip()

        # CRITICAL: Never silently checkpoint a crashed/killed/failed subprocess.
        if proc.returncode != 0:
            detail = raw_stderr or raw_stdout or f"exit code {proc.returncode}"
            raise AdapterExecutionError(
                f"Agent CLI '{cmd[0]}' failed on '{req.skill_ref}' (returncode={proc.returncode}): {detail}",
                returncode=proc.returncode,
                stderr=raw_stderr,
            )

        output, parsed_data, api_usage = self._parse_json_payload(raw_stdout)

        data: Dict[str, Any] = {
            "returncode": proc.returncode,
            "adapter": self.name,
            "model": resolve_model(self.name, model=req.model, tier=req.tier),
        }
        data.update(parsed_data)

        if req.kind == "check":
            ok, verdict_status = parse_check_verdict(output)
            data["verdict_status"] = verdict_status
        else:
            ok = True

        if api_usage is not None:
            return AgentResult(
                ok=ok,
                text=output,
                data=data,
                tokens_in=api_usage["input_tokens"],
                tokens_out=api_usage["output_tokens"],
                thinking_tokens=api_usage["thinking_tokens"],
                cache_read_tokens=api_usage["cache_read_tokens"],
                cache_write_tokens=api_usage["cache_write_tokens"],
                usage_source="api",
            )

        return AgentResult(
            ok=ok,
            text=output,
            data=data,
            tokens_in=t_in,
            tokens_out=estimate_tokens(output),
            usage_source="estimated",
        )


def build_adapter(
    adapter_name: str,
    custom_cmd: Optional[str] = None,
    mock_script: Optional[Dict[str, Any]] = None,
    timeout: int = 300,
    json_usage: bool = False,
) -> BaseAdapter:
    if adapter_name == "dry-run":
        return DryRunAdapter()
    if adapter_name == "mock":
        return MockAdapter(script=mock_script)
    if adapter_name == "custom":
        if not custom_cmd:
            raise ValueError("--adapter custom requires --cmd '<command>'")
        return CLIAdapter("custom", command=shlex.split(custom_cmd), timeout=timeout, json_usage=json_usage)
    if adapter_name in CLI_PRESETS:
        return CLIAdapter(adapter_name, timeout=timeout, json_usage=json_usage)
    raise ValueError(f"Unsupported adapter '{adapter_name}'. Choose from: mock, dry-run, claude, codex, gemini, custom.")
