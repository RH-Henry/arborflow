# 🌳 ArborFlow

[![CI](https://github.com/RH-Henry/arborflow/actions/workflows/ci.yml/badge.svg)](https://github.com/RH-Henry/arborflow/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![Dependencies: Zero](https://img.shields.io/badge/dependencies-0%20(stdlib%20only)-brightgreen.svg)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow.svg)](LICENSE)

**Hierarchical Skill Trees + 0-Token Python-Like Workflow Runtime for AI Coding Agents.**

Stop dumping 500 lines of instructions into `AGENTS.md` or `CLAUDE.md` — and stop paying LLM tokens just to execute loops, conditionals, and retries.

- **Hierarchical Skill Tree**: Organize skills into clean domain folders (`always-on/`, `3d/blender/1.modeling/`, `backend/api/…`) with automatic rule inheritance (`_always.md`).
- **0-Token `.flow` Workflow Language**: Write (or let your AI write) simple Python-like workflows with untyped variables, `if`, `for`, `while`, `parallel()`, and human `gate()`. The deterministic runtime executes all control flow in **0 tokens** and wakes an LLM **only** on `call()` / `check()` — injecting *only* the exact `SKILL.md` + inherited rules.
- **One Source of Truth, Multi-Agent Sync**: Compile a tiny managed routing block into `AGENTS.md`, `CLAUDE.md`, and `.cursor/rules/arborflow.mdc` in one command.
- **Static Linter + Crash Resume + Graph Visualizer**: Catch broken skill links and unbounded loops in CI, resume interrupted runs with **0-token checkpoint replay**, and render ASCII trees or Mermaid flowcharts.
- **Zero Dependencies**: Pure Python 3.10+ stdlib. Works with `claude`, `codex`, `gemini`, custom CLI commands, or `--adapter mock` / `--adapter dry-run`.

---

## ⚡ Install in 10 Seconds

### Option 1 — Tell your AI agent directly (recommended)
This repo ships with a top-level [`SKILL.md`](SKILL.md) and zero external dependencies. Just tell Claude Code, Cursor, Codex, or Antigravity:

> **"Install this skill: `https://github.com/RH-Henry/arborflow`"**

### Option 2 — Install as a CLI (`pip` / `uv`)
```bash
pip install git+https://github.com/RH-Henry/arborflow.git
```

### Option 3 — Zero-install (clone & run immediately)
```bash
git clone https://github.com/RH-Henry/arborflow.git
python3 arborflow/scripts/arborflow.py --help
```

---

## 📊 How ArborFlow Compares

### 1. Architecture Comparison

| Capability | Flat `AGENTS.md` / `CLAUDE.md` | Flat `skills/*/SKILL.md` | **🌳 ArborFlow** |
| :--- | :---: | :---: | :---: |
| Startup context stays compact as skills grow | ❌ Bloats linearly | ⚠️ Flat metadata list | ✅ **Compact tree router (-72% to -80%+)** |
| Inherited permanent rules per domain (`always-on/` + `_always.md`) | ⚠️ Manual copy-paste | ❌ Not built-in | ✅ **Automatic folder inheritance** |
| Loops, retries & variables execute in **0 tokens** | ❌ LLM re-reads loop every turn | ❌ Prose only | ✅ **Deterministic Python-like `.flow` runtime** |
| Parallel skill execution | ❌ Sequential prose | ❌ Sequential | ✅ **Native `parallel(call(...), call(...))`** |
| Human approval gates before costly steps | ⚠️ Best-effort prose | ⚠️ Best-effort prose | ✅ **Deterministic `gate("Approve?")`** |
| Crash recovery without paying twice | ❌ Restart from scratch | ❌ Restart from scratch | ✅ **`--resume <run_id>` (0-token replay)** |
| Static CI linter (broken links, cycles, infinite loops) | ❌ None | ❌ None | ✅ **`arborflow check` (exit code 1 on errors)** |
| Sync `AGENTS.md` + `CLAUDE.md` + Cursor from one source | ❌ Drift across files | ❌ Manual | ✅ **`arborflow sync` (safe managed blocks)** |

### 2. Reproducible Token Benchmarks

Run these exact commands in this repo to verify every number:

```bash
python3 scripts/arborflow.py stats --root examples/blender-pipeline/skills
python3 scripts/arborflow.py stats --root examples/studio-workspace/skills
```

| Workspace Example | Contents | Flat Context Cost | ArborFlow Router | Context Saved |
| :--- | :--- | ---: | ---: | ---: |
| [`examples/blender-pipeline`](examples/blender-pipeline) | 5 skills, 1 `.flow`, 2 rules | ~1,197 tokens | **~336 tokens** | **-71.9%** |
| [`examples/studio-workspace`](examples/studio-workspace) | 13 skills, 2 `.flow`, 3 rules (3D + Backend + Frontend + DevOps) | ~3,105 tokens | **~609 tokens** | **-80.4%** |

> **Why this compounds in loops:** In a flat 13-skill workspace (~3,105 tokens loaded at startup), an 8-step retry workflow re-sends that entire flat catalog on every turn (`8 × 3,105 = ~24,840 tokens` of overhead alone). With ArborFlow's 0-token runtime, the **entire 8-call Blender retry pipeline** below sends only **3,010 input tokens total** — and replaying after a crash costs **0 tokens**.

---

## 🎬 Concrete Walkthrough: 3D Blender Asset Pipeline

Imagine a 3D studio automating asset production for a **`mecha helmet`** with a strict `15,000` triangle budget:

### 1. Organize skills into a clean folder tree
```text
examples/blender-pipeline/skills/
├── always-on/
│   └── studio-rules.md          # Global rules inherited by EVERY call
└── 3d/
    └── blender/
        ├── _always.md           # Blender-specific rules (Blender 4.2+, Apply Scale, naming)
        ├── asset.flow           # 0-token executable workflow
        ├── 1.modeling/SKILL.md
        ├── 2.topology/SKILL.md
        ├── 3.materials/SKILL.md
        ├── 4.lights/SKILL.md
        └── 5.rendering/SKILL.md
```

### 2. Write (or let your AI write) `asset.flow`
```python
asset = input("asset", "stylized sci-fi crate")
max_polys = input("max_polys", 15000)

log(f"Starting Blender asset pipeline for '{asset}' (budget <= {max_polys} tris)")

# Step 1: Blockout modeling (loads ONLY 1.modeling/SKILL.md + 2 inherited rules)
mesh = call("3d/blender/1.modeling", asset=asset)

# Step 2: Bounded 0-token retry loop until topology check returns PASS
passed = False
for attempt in range(3):
    topo = call("3d/blender/2.topology", mesh=mesh, max_polys=max_polys, attempt=attempt + 1)
    review = check(
        "3d/blender/2.topology",
        criteria=f"Zero n-gons, clean quad edge loops, triangle count <= {max_polys}",
        output=topo,
    )
    if review.ok:
        log(f"Topology approved on attempt {attempt + 1}")
        mesh = topo
        passed = True
        break
    log(f"Topology attempt {attempt + 1} failed, retrying...")
    mesh = topo

# Step 3 & 4: Materials and Lighting execute concurrently
materials, lights = parallel(
    call("3d/blender/3.materials", mesh=mesh, style=asset),
    call("3d/blender/4.lights", mesh=mesh, mood="three-point studio"),
)

# Step 5: Human approval gate before expensive 4K Cycles render
if gate(f"Approve materials & lighting for '{asset}' before 4K Cycles render?"):
    final = call("3d/blender/5.rendering", materials=materials, lights=lights, engine="cycles")
    log("Final render complete!")
    return final
```

### 3. Run it right now (zero API keys needed!)
```bash
python3 scripts/arborflow.py run examples/blender-pipeline/skills/3d/blender/asset.flow \
  --adapter mock \
  --mock-script examples/blender-pipeline/demo-retry.json \
  --input asset="mecha helmet" \
  --auto-approve \
  --run-id demo01
```

**Actual output:**
```text
[flow] Starting Blender asset pipeline for 'mecha helmet' (budget <= 15000 tris)
[mock] call('3d/blender/1.modeling') (+2 inherited rule(s))
[mock] call('3d/blender/2.topology') (+2 inherited rule(s))
[mock] check('3d/blender/2.topology') (+2 inherited rule(s))
[flow] Topology attempt 1 failed, retrying...
[mock] call('3d/blender/2.topology') (+2 inherited rule(s))
[mock] check('3d/blender/2.topology') (+2 inherited rule(s))
[flow] Topology approved on attempt 2
[parallel] Running 2 agent call(s) concurrently...
[gate:auto-approved] Approve materials & lighting for 'mecha helmet' before 4K Cycles render?
[mock] call('3d/blender/5.rendering') (+2 inherited rule(s))
[flow] Final render complete!

ArborFlow Run Summary
==========================================
Run ID            : demo01
Adapter           : mock
0-token flow ops  : 24
Agent calls       : 8 (cached replays: 0)
Tokens (in / out) : 3,010 / 168
```

### 4. Resume an interrupted run in 0 tokens
If your machine sleeps or an agent CLI fails at step 6, resume from the exact checkpoint:
```bash
python3 scripts/arborflow.py run examples/blender-pipeline/skills/3d/blender/asset.flow \
  --adapter mock \
  --mock-script examples/blender-pipeline/demo-retry.json \
  --input asset="mecha helmet" \
  --resume demo01
```
```text
ArborFlow Run Summary
==========================================
Run ID            : demo01
0-token flow ops  : 24
Agent calls       : 0 (cached replays: 8)
Tokens (in / out) : 0 / 0
```

### 5. Auto-generated Mermaid graph (`arborflow graph --flow ...`)
```mermaid
flowchart TD
    S1(["Start: asset.flow"]) --> CALL2["call: 3d/blender/1.modeling"]
    CALL2 --> LOOP3{"for attempt in range(3)"}
    LOOP3 --> CALL4["call: 3d/blender/2.topology"]
    CALL4 --> CHECK5["check: 3d/blender/2.topology"]
    CHECK5 --> IF6{"review.ok?"}
    IF6 -->|"next"| LOOP3
    LOOP3 --> PAR8["parallel fork"]
    PAR8 --> CALL10["call: 3d/blender/3.materials"]
    PAR8 --> CALL11["call: 3d/blender/4.lights"]
    CALL10 --> JOIN9["parallel join"]
    CALL11 --> JOIN9
    JOIN9 --> GATE12{{"Gate: Approve materials & lighting before 4K render?"}}
    GATE12 --> CALL13["call: 3d/blender/5.rendering"]
    CALL13 --> E14(["Done"])
```

---

## 🛠️ CLI Reference

```bash
# Scaffold a starter skill tree + demo workflow
arborflow init --root skills

# Static linter: syntax, broken skill paths, unbounded loops, circular flows, depth (CI-ready)
arborflow check --root examples/studio-workspace/skills

# Exact flat-vs-tree context token savings report
arborflow stats --root examples/studio-workspace/skills

# Compile & sync compact managed routing blocks to AGENTS.md, CLAUDE.md, and Cursor
arborflow sync --root examples/studio-workspace/skills --targets agents,claude,cursor

# Render ASCII skill tree or Mermaid flowchart
arborflow graph --root examples/blender-pipeline/skills
arborflow graph --flow examples/blender-pipeline/skills/3d/blender/asset.flow

# Execute with real agent CLIs or dry-run preview
arborflow run path/to/workflow.flow --adapter dry-run
arborflow run path/to/workflow.flow --adapter claude --input asset="mecha helmet"
arborflow run path/to/workflow.flow --adapter codex
arborflow run path/to/workflow.flow --adapter gemini
arborflow run path/to/workflow.flow --adapter custom --cmd "my-agent --prompt {prompt}"
```

---

## 🧩 `.flow` Language Reference

ArborFlow parses `.flow` files with Python's `ast` module into a **strict, sandboxed AST** (no `import`, no `exec`, no dunder access, hard loop iteration cap).

| Construct | Tokens | Description |
| :--- | :---: | :--- |
| `x = value`, `f"..."`, lists, dicts, math | **0** | Simple untyped Python-like variables & expressions |
| `if / elif / else`, `for`, `while`, `break`, `continue`, `return` | **0** | Deterministic control flow with safety cap (`max_loop_iters=50`) |
| `input("key", default)` | **0** | Read `--input key=val` passed via CLI |
| `use("path/to/rule.md")` | **0** | Attach an extra rule file to subsequent calls |
| `gate("Approve?")` | **0** | Interactive human approval prompt (`--auto-approve` for CI) |
| `log("...")` | **0** | Progress logging |
| `shell("cmd")` | **0** | Deterministic local command (opt-in via `--allow-shell`) |
| `call("skill/id", **inputs)` | **LLM** | Invoke agent with *only* that `SKILL.md` + inherited rules |
| `check("skill/id", criteria="...", **inputs)` | **LLM** | Verification step returning `Result` with `.ok` (`PASS` / `FAIL`) |
| `parallel(call(...), call(...))` | **LLM** | Execute multiple agent calls concurrently via thread pool |
| `run_flow("other.flow", **inputs)` | **0** | Compose nested `.flow` workflows |

---

## 🧪 Running Tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

---

## 📄 License

MIT © 2026 ArborFlow Contributors
