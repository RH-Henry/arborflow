"""Agent CLI adapters (mock, dry-run, claude, codex, gemini, custom shell command)."""

from __future__ import annotations

import json
import shlex
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from arborflow.tree import estimate_tokens


@dataclass
class AgentRequest:
    kind: str  # "call" or "check"
    skill_ref: str
    skill_path: Path
    skill_content: str
    rules: List[tuple[Path, str]]
    inputs: Dict[str, Any]
    criteria: Optional[str] = None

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
                "Start your response with `PASS` or `FAIL` on the first line, followed by concise reasoning."
            )
        else:
            sections.append(
                "## EXECUTION TASK\n\n"
                "Follow ONLY the active skill and permanent rules above using the provided inputs. "
                "Return a clear, concise output."
            )

        return "\n\n---\n\n".join(sections)


@dataclass
class AgentResult:
    ok: bool
    text: str
    data: Dict[str, Any] = field(default_factory=dict)
    tokens_in: int = 0
    tokens_out: int = 0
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
        summary = f"[dry-run] Would invoke '{req.skill_ref}' ({t_in} input tokens, {len(req.rules)} inherited rule(s))"
        return AgentResult(ok=True, text=summary, data={"skill": req.skill_ref}, tokens_in=0, tokens_out=0)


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
                ok = not text.upper().startswith("FAIL")
                data = {}
            return AgentResult(ok=ok, text=text, data=data, tokens_in=t_in, tokens_out=estimate_tokens(text))

        if req.kind == "check":
            # Default demo behavior: fail once then pass on retry if called multiple times,
            # or pass immediately if criteria doesn't mention retry.
            text = f"PASS: Verified '{req.skill_ref}' against criteria ({req.criteria or 'default'})"
            return AgentResult(ok=True, text=text, data={"attempt": count}, tokens_in=t_in, tokens_out=estimate_tokens(text))

        text = f"[mock:{req.skill_ref}] Completed with inputs={list(req.inputs.keys())}"
        return AgentResult(
            ok=True,
            text=text,
            data={"skill": req.skill_ref, "inputs": req.inputs, "attempt": count},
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

    def __init__(self, name: str, command: Optional[List[str]] = None, timeout: int = 300):
        self.name = name
        self.command = command or CLI_PRESETS.get(name)
        if not self.command:
            raise ValueError(f"Unknown CLI adapter '{name}'. Use claude, codex, gemini, or --cmd.")
        self.timeout = timeout

    def invoke(self, req: AgentRequest) -> AgentResult:
        prompt = req.render_prompt()
        t_in = estimate_tokens(prompt)

        # If `{prompt}` placeholder is present in command, substitute it; otherwise pass prompt via stdin or final arg.
        if any("{prompt}" in part for part in self.command):
            cmd = [part.replace("{prompt}", prompt) for part in self.command]
            stdin_data = None
        else:
            cmd = list(self.command) + [prompt]
            stdin_data = None

        try:
            proc = subprocess.run(
                cmd,
                input=stdin_data,
                capture_output=True,
                text=True,
                timeout=self.timeout,
                check=False,
            )
        except FileNotFoundError as exc:
            raise RuntimeError(
                f"Agent CLI '{cmd[0]}' was not found on PATH. Install it or use --adapter mock / --adapter dry-run."
            ) from exc

        output = (proc.stdout or "").strip()
        if proc.returncode != 0 and not output:
            output = (proc.stderr or "").strip() or f"Command exited with code {proc.returncode}"

        ok = proc.returncode == 0
        if req.kind == "check" and output:
            first_line = output.splitlines()[0].strip().upper()
            if first_line.startswith("FAIL"):
                ok = False
            elif first_line.startswith("PASS"):
                ok = True

        data: Dict[str, Any] = {"returncode": proc.returncode}
        # Attempt JSON parse if the agent returned a JSON object
        if output.startswith("{") and output.endswith("}"):
            try:
                parsed = json.loads(output)
                if isinstance(parsed, dict):
                    data.update(parsed)
            except json.JSONDecodeError:
                pass

        return AgentResult(
            ok=ok,
            text=output,
            data=data,
            tokens_in=t_in,
            tokens_out=estimate_tokens(output),
        )


def build_adapter(
    adapter_name: str,
    custom_cmd: Optional[str] = None,
    mock_script: Optional[Dict[str, Any]] = None,
    timeout: int = 300,
) -> BaseAdapter:
    if adapter_name == "dry-run":
        return DryRunAdapter()
    if adapter_name == "mock":
        return MockAdapter(script=mock_script)
    if adapter_name == "custom":
        if not custom_cmd:
            raise ValueError("--adapter custom requires --cmd '<command>'")
        return CLIAdapter("custom", command=shlex.split(custom_cmd), timeout=timeout)
    if adapter_name in CLI_PRESETS:
        return CLIAdapter(adapter_name, timeout=timeout)
    raise ValueError(f"Unsupported adapter '{adapter_name}'. Choose from: mock, dry-run, claude, codex, gemini, custom.")
