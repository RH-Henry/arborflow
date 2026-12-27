# arborflow

[![CI](https://github.com/RH-Henry/arborflow/actions/workflows/ci.yml/badge.svg)](https://github.com/RH-Henry/arborflow/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-zero-brightgreen.svg)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-lightgrey.svg)](LICENSE)

**Deterministic, 0-token agent orchestration — stop paying an LLM to run `for` loops.**

Native skill loaders (`SKILL.md`, `.claude/skills/`, `.cursor/rules/`) help an agent lazy-load a single file, but they don't give you **deterministic control flow**. ArborFlow pairs a **0-token Python-like `.flow` runtime** (bounded loops, conditionals, `parallel()` fan-out, human `gate()` approvals, crash-proof `--resume` checkpoints, per-step `fast|balanced|pro` model routing) with a **hierarchical skill tree** that compiles domain-adapted `_brief.md` overviews and tiny routers for `AGENTS.md`, `CLAUDE.md`, and Cursor.

- **Deterministic control flow in 0 tokens** — variables, `for`/`while`/`if`, `parallel()`, and `gate()` run locally in Python's sandboxed `ast`; your agent (`claude`, `codex`, `gemini`, or any CLI) only wakes up when a step needs intelligence
- **Zero dependencies** — pure Python 3.10+ standard library, one source of truth synced to `AGENTS.md`, `CLAUDE.md`, and Cursor
- **Battle-tested across 48 fresh runs** — see all model reports in [`benchmarks/`](benchmarks/)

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

## Live Benchmark: 48 Fresh Agents Across Two Models (35-Skill Repo)

> Full per-model reports and the reproducible zero-cheat protocol live in **[`benchmarks/`](benchmarks/)** ([`gpt-6-luna`](benchmarks/gpt-6-luna/v3-35-skills.md) · [`helium-medium`](benchmarks/helium-medium/v3-35-skills.md) · [`PROTOCOL.md`](benchmarks/PROTOCOL.md)). PRs for new models and native lazy-skill baselines are welcome!

We ran the exact same **35-skill + 8-rule** benchmark (`n = 3` A/B pairs × 4 real-world scenarios, strict A→B / B→A alternation, **zero hints** in user prompts) across **two completely independent models and runtimes**:

1. **GPT-6 Luna (`codex` CLI `0.178`, Windows 11, 24 fresh runs)** — **real `usage_source=api` JSON token counters** (`input`, `cached_input`, `output`, `reasoning`) with ~94% prompt caching.
2. **Helium Medium (Ubuntu 24.04 VM, 24 fresh runs)** — isolated fresh agents measuring context read (`estimated`), wall-clock time, AST/pytest/hidden-test scores, and double-blind 3D votes.

![ArborFlow v3 Live Benchmark Results](docs/assets/benchmark_v3.svg)

### 1. GPT-6 Luna / Codex CLI (`usage_source = api`, 12 vs 12 runs)

| Metric (medians across all 12 runs/arm) | ArborFlow (A) | Flat `AGENTS.md` (B) | Delta |
| :--- | ---: | ---: | :---: |
| **Gross input tokens** *(measured API)* | **247,796** *(mean 263k)* | 353,912 *(mean 410k)* | **-30.0%** *(mean -35.8%)* |
| **Uncached input tokens** *(measured API)* | **16,034** | 21,903 | **-26.8%** |
| **Output tokens** *(measured API)* | **4,343** | 4,887 | **-11.1%** |
| **Reasoning tokens** *(measured API)* | **522** | 770 | **-32.2%** |
| **S1 — Repo workflow** *(AST / pytest)* | 5/5 AST, 100% green | 5/5 AST, 100% green | Parity |
| **S2 — Given workflow** *(4 hidden tests)* | **4/4 median** *(2, 4, 4)* | 3/4 median *(2, 3, 4)* | **A wins** *(+1 pair, 2 ties)* |
| **S3 — Vague multi-domain prompt** *(0/8)* | 6, 7, 7/8 *(100% pytest)* | **7, 7, 7/8** *(100% pytest)* | Slight edge B |
| **S4 — Creative 3D** *(double-blind + API)* | **232k in / 149 s** *(1W–1L–1T)* | 472k in / 240 s *(1W–1L–1T)* | **-50.8% tokens, -38% time** |

> **Real-world Codex CLI discovery:** Flat `AGENTS.md` (63 KB for 35 skills) **exceeded Codex CLI's default 32,768-byte instruction limit and got silently truncated** until manually overridden to 100 KB. ArborFlow's compiled router is **6.8 KB** — 5× under the default limit out of the box.

### 2. Helium Medium (Ubuntu 24.04 VM, 12 vs 12 runs)

| Scenario (`n = 3` pairs each) | Context read *(est.)* | Wall-clock median *(meas.)* | Quality / Outcome *(meas.)* | Autonomous routing *(meas.)* |
| :--- | :---: | :---: | :---: | :---: |
| **S1 — Repo workflow** *(FastAPI CRUD)* | **5,542** vs 15,779 (**-64.9%**) | **67.0 s** vs 77.0 s (**-13%**) | **5/5** AST both, 100% pytest | **3/3** `_brief.md` (1.00/1.00) |
| **S2 — Given workflow** *(4 hidden tests)* | **5,683** vs 15,779 (**-64.0%**) | 74.0 s vs **70.0 s** *(avg 69.7 vs 70.3)* | **4/4** hidden both | **3/3** `_brief.md` + `fix.flow` |
| **S3 — Vague prompt** *(Billing webhook)* | **7,340** vs 15,779 (**-53.5%**) | **78.0 s** vs 91.0 s (**-14%**) | **8/8** checks both, 100% pytest | **3/3** dual `_brief.md` (1.00/1.00) |
| **S4 — Creative 3D** *(double-blind)* | **5,002** vs 15,779 (**-68.3%**) | 352 s vs 339 s *(parallel)* | **ArborFlow wins 2–1** *(close)* | **3/3** `_brief.md` + `asset.flow` |

### Real test renders (Headless Blender 4.0 Cycles CPU)

From our earlier blind A/B field test (`n = 1`, 13-skill studio repo, `-77.1%` startup tokens, `-13.4%` wall-clock time, `0` n-gons on both) — seeing Run B's slightly more cinematic framing is what motivated building the domain-adapted `3d/blender/_brief.md` that later flipped double-blind 3D (**S4**) from **0–3** to **3W–2L–1T** across both models:

| Run A — ArborFlow Project (Blind) | Run B — Flat `AGENTS.md` Project (Control) |
| :---: | :---: |
| ![Patagonia sunrise rendered in Blender 4.0 Cycles with ArborFlow](docs/assets/patagonia_arborflow.png) | ![Patagonia sunrise rendered in Blender 4.0 Cycles with flat AGENTS.md](docs/assets/patagonia_flat.png) |

### Key findings & honest trade-offs
- **Real API savings survive ~94% prompt caching**: on GPT-6 Luna (`usage_source=api`), ArborFlow still cut **-30.0% gross input**, **-26.8% uncached input**, **-11.1% output**, and **-32.2% reasoning tokens**.
- **Spontaneous `_brief.md` adoption (`20/21` = 95.2%)**: with zero hints in user prompts, Helium read `_brief.md` in `12/12` runs and GPT-6 Luna in `8/9` S1–S3 runs.
- **Crash recovery verified on live `codex` CLI (`T4`)**: `--adapter codex --json-usage --resume` replayed step 1 in **0 tokens** and reported `usage_source=api`. (Hitting the old `100,000`-token default cap on T4 led us to fix OpenAI `cached_input_tokens` double-counting in `adapters.py` and make `--max-tokens` opt-in by default.)
- **Honest caveats (where Flat still ties or wins)**:
  - On **GPT-6 Luna S1–S3**, ArborFlow had a higher median wall-clock time (`~445 s` vs `~135 s`, a `+300 s` jump on 2/3 runs) *despite using fewer input, output, and reasoning tokens* — we added an explicit guardrail in compiled `AGENTS.md` instructing interactive sessions to treat `.flow` as a checklist and never spawn nested `arborflow run` subprocesses.
  - On **Helium S2** (explicit prompt-dictated steps), Flat was slightly faster in median (`70 s` vs `74 s`) and slightly shorter in diff (`244` vs `263` lines); on **GPT-6 Luna S3**, Flat edged quality `7,7,7/8` vs `6,7,7/8`.
  - On tiny repos (< 10 skills, no multi-step loops), a plain `AGENTS.md` is simpler and fine.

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

| Capability | Flat `AGENTS.md` | Native lazy `skills/*` | **ArborFlow** |
| :--- | :---: | :---: | :---: |
| Startup context stays tiny at 35–50+ skills | No | Yes | **Yes (branch router)** |
| Permanent rules never forgotten (`always-on/` + `_always.md`) | Manual | Partial | **Inlined + inherited** |
| Holistic branch context in 1 read (`_brief.md`) | No | No | **Auto-compiled by domain** |
| Deterministic control flow (`for`, `while`, `if`, vars) in 0 tokens | No | No | **Yes (`.flow` runtime)** |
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

`.flow` is a **sandboxed subset of Python** (no `import`, no `eval`/`exec`, no `_dunder` access; default anti-burn caps: `max_calls=25`, `max_loop_iters=50`, plus opt-in `--max-tokens N`; pass `--continuous` for explicit continuous-improvement loops).

- **0-token control flow**: untyped variables, `f"..."`, lists, dicts, math, `if`/`elif`/`else`, `for`, `while`, `break`, `continue`, `return`, `input("key", default)`, `use("rule.md")`, `gate("Approve?")`, `log("...")`, `run_flow("sub.flow")`, `shell("cmd")` *(opt-in via `--allow-shell`)*.
- **Agent calls with per-step model routing**:
  - `res = call("domain/skill", tier="pro", effort="high", **inputs)` → returns `Result` (`.ok`, `.text`, `.data`)
  - `verdict = check("domain/skill", criteria="...", tier="fast", **inputs)` → returns `Result` with `.ok` (`PASS`/`FAIL`)
  - `a, b = parallel(call(..., adapter="claude", model="opus"), call(..., adapter="gemini", model="gemini-2.5-flash"))` → runs concurrently
  - Portable `tier` mapping: `fast` (`haiku` / `gpt-5-mini` / `gemini-2.5-flash-lite`), `balanced` (`sonnet` / `gpt-5-codex` / `gemini-2.5-flash`), `pro` (`opus` / `gpt-5.2-codex` / `gemini-2.5-pro`).
- **Built-in pure helpers**: `range`, `len`, `str`, `int`, `float`, `bool`, `min`, `max`, `abs`, `round`, `lower`, `upper`, `strip`, `contains`, `join`, `split`, `get`.

Full AI authoring instructions live in [`SKILL.md`](SKILL.md).

---

## Development & Contributing

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

### Contribute Benchmarks & Pull Requests
We actively welcome PRs — especially **independent benchmarks on new models** (Claude, Gemini, Qwen, DeepSeek, etc.) and **3-arm comparisons against native lazy skill loading** (`.claude/skills/`, `.codex/skills/`, `.cursor/rules/`):

- Browse all model reports in **[`benchmarks/`](benchmarks/)** (organized by model: [`gpt-6-luna`](benchmarks/gpt-6-luna/v3-35-skills.md), [`helium-medium`](benchmarks/helium-medium/v3-35-skills.md)).
- Follow the zero-cheat **[Benchmark Protocol](benchmarks/PROTOCOL.md)**, add your report under `benchmarks/<model-slug>/`, update `benchmarks/README.md`, and open a Pull Request.

MIT License — PRs, issues, benchmarks, and `.flow` templates welcome.
