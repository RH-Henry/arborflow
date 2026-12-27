# arborflow

[![CI](https://github.com/RH-Henry/arborflow/actions/workflows/ci.yml/badge.svg)](https://github.com/RH-Henry/arborflow/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-zero-brightgreen.svg)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-lightgrey.svg)](LICENSE)

**Stop paying an LLM to run `for` loops — and stop stuffing 30+ skills into a flat `AGENTS.md`.**

ArborFlow organizes your AI agent skills into a normal folder tree, compiles domain-adapted `_brief.md` overviews + tiny routers for `AGENTS.md`, `CLAUDE.md`, and Cursor, and executes multi-step `.flow` workflows locally in **0 tokens** (loops, conditionals, parallel calls, approval gates, crash checkpoints) — waking your agent (`claude`, `codex`, `gemini`, or any CLI) only when a step actually needs intelligence.

- **Zero dependencies** (pure Python 3.10+ standard library)
- **One source of truth** synced across `AGENTS.md`, `CLAUDE.md`, and `.cursor/rules/arborflow.mdc`
- **Built-in safety** (sandboxed AST parser, `--max-calls` / `--max-tokens` anti-burn caps, 0-token `--resume` checkpoints)

![How ArborFlow Works](docs/assets/how_it_works.svg)

---

## Installation & Quickstart

Pick whichever setup fits your workflow best.

### Option 1 — Let your AI agent install it (fastest)
This repository ships with a top-level [`SKILL.md`](SKILL.md) and a zero-install runner script. Paste this into **Claude Code**, **Codex**, **Cursor**, or **Antigravity**:

> **Install this skill: `https://github.com/RH-Henry/arborflow`**

Your agent will know how to organize existing skills into a tree, add new skills with `arborflow add`, lint everything, sync `AGENTS.md` / `CLAUDE.md`, and author `.flow` pipelines.

### Option 2 — Install the CLI via `pip`
```bash
pip install git+https://github.com/RH-Henry/arborflow.git
```

Verify the installation:
```bash
arborflow --help
```

### Option 3 — Clone and run with zero install
No `pip`, no virtual environment, no third-party packages:
```bash
git clone https://github.com/RH-Henry/arborflow.git
python3 arborflow/scripts/arborflow.py --help
```

### Your first 4 commands (takes 30 seconds)
```bash
# 1. Scaffold a skill tree in your repo (or pass --global for ~/.arborflow/skills)
arborflow init --root skills

# 2. Add an existing skill (local folder, file, or GitHub URL) into a branch
arborflow add ./my-skill --into backend/api

# 3. Validate links, frontmatter, and workflows (CI-ready)
arborflow check --root skills

# 4. Compile _brief.md files and sync AGENTS.md, CLAUDE.md, and Cursor
arborflow sync --root skills --targets agents,claude,cursor
```

> **Tip:** Want to see how many startup tokens you save right away? Run `arborflow stats --root skills`.

---

## Why ArborFlow?

Once a repo grows past ~10–15 agent skills, two things break fast:

1. **Flat `AGENTS.md` / `CLAUDE.md` becomes a junk drawer.** Every session pays to load Blender rules while fixing SQL queries, or React rules while editing Dockerfiles. Context bloats and unrelated instructions collide.
2. **Prose workflows are flaky and expensive.** Asking an LLM to *"repeat step 2 until it passes, run 3 and 4 in parallel, then ask me before 5"* re-reads the entire loop every turn, occasionally skips checks, and loses progress if a CLI crashes or hits a quota limit.

ArborFlow fixes both with three simple primitives:
- **Hierarchical skill tree** (`skills/<domain>/<skill>/SKILL.md`) with automatic rule inheritance (`always-on/` for global rules, `_always.md` for branch rules).
- **Auto-compiled `_brief.md`** for every multi-skill branch (`creative`, `engineering`, `ops`, `data`, `docs`) — gives the agent branch rules, holistic direction, and a compact skill map in **1 single read** (avoiding sequential tunnel vision).
- **Sandboxed `.flow` runtime** — Python-like syntax parsed with `ast.parse` (no `import`, no `exec`, hard loop/call/token caps). Each `call()` sends *only* that skill's `SKILL.md` + inherited rules.

---

## Example: A 5-Step Pipeline in 0-Token Control Flow

Put your skills in normal folders:

```text
skills/
├── always-on/
│   └── studio-rules.md          # Inlined into AGENTS.md / CLAUDE.md
└── 3d/
    └── blender/
        ├── _always.md           # Inherited by every skill under 3d/blender/
        ├── _brief.md            # Auto-compiled by `arborflow sync`
        ├── asset.flow           # 0-token executable workflow
        ├── 1.modeling/SKILL.md
        ├── 2.topology/SKILL.md
        ├── 3.materials/SKILL.md
        ├── 4.lights/SKILL.md
        └── 5.rendering/SKILL.md
```

Write (or let your agent write) `asset.flow`:

```python
asset = input("asset", "mecha helmet")
max_polys = input("max_polys", 15000)

mesh = call("3d/blender/1.modeling", asset=asset)

# Bounded retry loop — runs locally in 0 tokens
for attempt in range(3):
    topo = call("3d/blender/2.topology", mesh=mesh, max_polys=max_polys)
    review = check("3d/blender/2.topology", criteria=f"0 n-gons, <= {max_polys} tris", output=topo)
    if review.ok:
        mesh = topo
        break
    mesh = topo

# Materials and lighting run concurrently (per-step model/tier routing supported)
materials, lights = parallel(
    call("3d/blender/3.materials", mesh=mesh, style=asset, tier="balanced"),
    call("3d/blender/4.lights", mesh=mesh, mood="three-point studio", tier="fast"),
)

# Human approval gate before an expensive final render
if gate(f"Approve materials & lighting for '{asset}' before 4K render?"):
    call("3d/blender/5.rendering", materials=materials, lights=lights, tier="pro")
```

### Try it right now (0 API keys required)
```bash
python3 scripts/arborflow.py run examples/blender-pipeline/skills/3d/blender/asset.flow \
  --adapter mock \
  --mock-script examples/blender-pipeline/demo-retry.json \
  --input asset="mecha helmet" \
  --auto-approve \
  --run-id demo01
```

If a step crashes, times out, or hits a quota limit halfway through, resume from the exact failed step — finished steps replay in **0 tokens**:
```bash
python3 scripts/arborflow.py run examples/blender-pipeline/skills/3d/blender/asset.flow --resume demo01
# Agent calls: 0 (cached replays: 8) | Tokens (in / out): 0 / 0
```

---

## Live Benchmark: 24 Fresh Agents on a 35-Skill Repo

We benchmarked **ArborFlow (`7a0a015`)** head-to-head against a **Flat `AGENTS.md`** containing the exact same **35 skills + 8 rules verbatim** (`~1,701` vs `~15,779` estimated startup tokens, **-89.2%**).

- **Setup**: **24 virgin, zero-context agents** (`n = 3` A/B pairs × 4 scenario families, strict A→B / B→A alternation, **Helium Medium**, Ubuntu 24.04 VM, Blender 4.0.2 Cycles CPU, `pytest 9.2`).
- **Zero hints**: 100% natural user prompts with **no mention** of `AGENTS.md`, `skills/`, `_brief.md`, or ArborFlow.
- **Zero cheating**: `measured` = real wall-clock time, `pytest`/AST/hidden-test scores, geometry audits, and human double-blind picks; `estimated` = token counts (`chars // 4`).

![ArborFlow v3 Live Benchmark Results](docs/assets/benchmark_v3.svg)

| Scenario (`n = 3` pairs each) | Context read *(est.)* | Wall-clock median *(meas.)* | Quality / Outcome *(meas.)* | Autonomous routing *(meas.)* |
| :--- | :---: | :---: | :---: | :---: |
| **S1 — Repo workflow**<br>*(FastAPI CRUD + pytest)* | **5,542** vs 15,779<br>(**-64.9%**) | **67.0 s** vs 77.0 s<br>(**-10.0 s / -13%**) | **5/5** AST both<br>100% pytest green | **3/3** `_brief.md`<br>1.00 recall / 1.00 prec. |
| **S2 — Given workflow**<br>*(4-step bugfix + 4 hidden tests)* | **5,683** vs 15,779<br>(**-64.0%**) | 74.0 s vs **70.0 s**<br>*(avg: 69.7 s vs 70.3 s)* | **4/4** hidden tests both<br>diff: 263 L vs **244 L** | **3/3** `_brief.md` + `fix.flow`<br>1.00 recall / 0.89 prec. |
| **S3 — Vague prompt**<br>*(Prod billing webhook, no steps)* | **7,340** vs 15,779<br>(**-53.5%**) | **78.0 s** vs 91.0 s<br>(**-13.0 s / -14%**) | **8/8** prod checks both<br>100% pytest green | **3/3** dual `_brief.md` *(API + DevOps)*<br>1.00 recall / 1.00 prec. |
| **S4 — Creative 3D Cycles**<br>*(Double-blind human vote, 3 scenes)* | **5,002** vs 15,779<br>(**-68.3%**) | 352 s vs 339 s<br>*(parallel, indicative)* | **ArborFlow wins 2–1** *(close)*<br>0 n-gons & 0 violations both | **3/3** `_brief.md` + `asset.flow` |

### Real test renders (Headless Blender 4.0 Cycles CPU)

From our earlier blind A/B field test (`n = 1`, 13-skill studio repo, `-77.1%` startup tokens, `-13.4%` wall-clock time, `0` n-gons on both) — seeing Run B's slightly more cinematic framing is what motivated building the domain-adapted `3d/blender/_brief.md` that later flipped the 3-scene double-blind benchmark (**S4**) from **0–3** to **2–1**:

| Run A — ArborFlow Project (Blind) | Run B — Flat `AGENTS.md` Project (Control) |
| :---: | :---: |
| ![Patagonia sunrise rendered in Blender 4.0 Cycles with ArborFlow](docs/assets/patagonia_arborflow.png) | ![Patagonia sunrise rendered in Blender 4.0 Cycles with flat AGENTS.md](docs/assets/patagonia_flat.png) |

### Key findings & honest trade-offs
- **100% spontaneous `_brief.md` adoption (`12/12`)**: with zero hints in user prompts, every ArborFlow agent read `_brief.md` first — including on **S3**, where all 3 agents spontaneously planned across **two domains** (`backend/api` + `devops/cloud`) with `1.00` recall and `1.00` precision.
- **Before vs After `_brief.md` (v2.1 → v3)**: before `_brief.md` + parallel reads existed, ArborFlow had a **`+15 s` latency penalty** on S1 and lost **0–3** in double-blind 3D renders. Commit `7a0a015` flipped S1 to **-10.0 s faster** and S4 to **2–1** (winning Canyon & Iceland, close loss on Highlands).
- **Crash recovery verified (`exit 1` & `SIGKILL`)**: killing step 4/6 of a `.flow` never poisoned the checkpoint; `--resume` replayed steps 1–3 in **0 tokens** (`cached_replays = 3`) and finished cleanly.
- **Where Flat still ties or wins**: on **S2** (every step already dictated in the user prompt), both hit `4/4` on hidden tests with identical average speed (`69.7 s` vs `70.3 s`), while Flat was slightly faster in median (`70 s` vs `74 s`) and produced a slightly shorter diff (`244` vs `263` lines). And on tiny repos (< 10 skills, no loops), a plain `AGENTS.md` is simpler and fine.

---

## Static Token Savings (Reproduce Locally)

```bash
python3 scripts/arborflow.py stats --root examples/blender-pipeline/skills
python3 scripts/arborflow.py stats --root examples/studio-workspace/skills
```

| Example | Contents | Flat `AGENTS.md` | ArborFlow router | Saved |
| :--- | :--- | ---: | ---: | ---: |
| [`examples/blender-pipeline`](examples/blender-pipeline) | 5 skills, 1 `.flow`, 2 rules | ~1,197 tokens | **~336 tokens** | **-71.9%** |
| [`examples/studio-workspace`](examples/studio-workspace) | 13 skills (3D, Backend, Frontend, DevOps), 2 `.flow`, 3 rules | ~3,105 tokens | **~609 tokens** | **-80.4%** |

---

## Comparison

| Capability | Flat `AGENTS.md` | Flat `skills/*` | **ArborFlow** |
| :--- | :---: | :---: | :---: |
| Startup context stays tiny at 35–50+ skills | No | Partial | **Yes (branch router)** |
| Permanent rules never forgotten (`always-on/` + `_always.md`) | Manual | No | **Inlined + inherited** |
| Holistic branch context in 1 read (`_brief.md`) | No | No | **Auto-compiled by domain** |
| Control flow (`for`, `while`, `if`, variables) in 0 tokens | No | No | **Yes (`.flow` runtime)** |
| Parallel steps & human approval gates | Prose only | No | **`parallel()` & `gate()`** |
| Resume after crash / quota limit without paying twice | No | No | **`--resume <run_id>`** |
| Per-step model & tier routing (`fast` / `balanced` / `pro`) | No | No | **Built-in** |
| CI linter (broken links, cycles, unbounded loops) | No | No | **`arborflow check`** |
| Sync `AGENTS.md`, `CLAUDE.md`, and Cursor from one tree | Manual | Manual | **`arborflow sync`** |

---

## CLI Cheat Sheet

```bash
arborflow init --root skills                                    # Scaffold a project skill tree (or --global)
arborflow add <url-or-path> --into 3d/blender                   # Add a skill into a branch, lint & auto-sync
arborflow check --root skills                                   # Static linter (CI-ready, exit 1 on errors)
arborflow stats --root skills                                   # Measure flat vs tree token savings
arborflow sync --root skills --targets agents,claude,cursor     # Compile _brief.md + sync router files
arborflow graph --root skills                                   # ASCII tree with per-skill token counts
arborflow graph --flow path/to/asset.flow                       # Auto-generated Mermaid flowchart
arborflow run path/to/asset.flow --adapter dry-run              # Preview prompts & token costs (0 calls)
arborflow run path/to/asset.flow --adapter claude --json-usage --max-calls 20 --max-tokens 80000
arborflow run path/to/asset.flow --adapter claude --continuous  # Explicitly allow unbounded continuous loops
arborflow run path/to/asset.flow --adapter codex --json-usage
arborflow run path/to/asset.flow --adapter gemini
arborflow run path/to/asset.flow --adapter custom --cmd "my-cli {prompt}"
```

---

## `.flow` Language Quick Reference

`.flow` is a **sandboxed subset of Python** (no `import`, no `eval`/`exec`, no `_dunder` access; default anti-burn caps: `max_calls=25`, `max_tokens=100,000`, `max_loop_iters=50`; pass `--continuous` for explicit continuous-improvement loops).

- **0-token control flow**: untyped variables, `f"..."`, lists, dicts, math, `if`/`elif`/`else`, `for`, `while`, `break`, `continue`, `return`, `input("key", default)`, `use("rule.md")`, `gate("Approve?")`, `log("...")`, `run_flow("sub.flow")`, `shell("cmd")` *(opt-in via `--allow-shell`)*.
- **Agent calls with per-step model routing**:
  - `res = call("domain/skill", tier="pro", effort="high", **inputs)` → returns `Result` (`.ok`, `.text`, `.data`)
  - `verdict = check("domain/skill", criteria="...", tier="fast", **inputs)` → returns `Result` with `.ok` (`PASS`/`FAIL`)
  - `a, b = parallel(call(..., adapter="claude", model="opus"), call(..., adapter="gemini", model="gemini-2.5-flash"))` → runs concurrently
  - Portable `tier` mapping: `fast` (`haiku` / `gpt-5-mini` / `gemini-2.5-flash-lite`), `balanced` (`sonnet` / `gpt-5-codex` / `gemini-2.5-flash`), `pro` (`opus` / `gpt-5.2-codex` / `gemini-2.5-pro`).
- **Built-in pure helpers**: `range`, `len`, `str`, `int`, `float`, `bool`, `min`, `max`, `abs`, `round`, `lower`, `upper`, `strip`, `contains`, `join`, `split`, `get`.

Full AI authoring instructions live in [`SKILL.md`](SKILL.md).

---

## Development

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

MIT License — PRs, issues, and workflow templates welcome.
