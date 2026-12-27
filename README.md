# arborflow

[![CI](https://github.com/RH-Henry/arborflow/actions/workflows/ci.yml/badge.svg)](https://github.com/RH-Henry/arborflow/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-zero-brightgreen.svg)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-lightgrey.svg)](LICENSE)

**Stop paying an LLM to run `for` loops.**

Organize your agent skills in a normal folder tree. Write multi-step pipelines in a tiny Python-like `.flow` file. ArborFlow runs the variables, loops, conditionals, parallel fan-out, and crash checkpoints locally in **0 tokens** — and only wakes your agent (`claude`, `codex`, `gemini`, or any CLI) when a step actually needs intelligence.

Zero dependencies. Pure Python standard library. One source of truth synced to `AGENTS.md`, `CLAUDE.md`, and Cursor.

---

## Look how simple this is

Say you have a 5-step 3D Blender pipeline (`modeling → topology → materials + lights → rendering`).

Instead of a 400-line prompt where the agent skips steps or loops forever, you put your skills in folders:

```text
skills/
├── always-on/
│   └── studio-rules.md          # Applied everywhere, automatically
└── 3d/
    └── blender/
        ├── _always.md           # Applied to every Blender skill
        ├── asset.flow           # 0-token executable workflow
        ├── 1.modeling/SKILL.md
        ├── 2.topology/SKILL.md
        ├── 3.materials/SKILL.md
        ├── 4.lights/SKILL.md
        └── 5.rendering/SKILL.md
```

And write (or let your AI write) `asset.flow`:

```python
asset = input("asset", "mecha helmet")
max_polys = input("max_polys", 15000)

mesh = call("3d/blender/1.modeling", asset=asset)

# Bounded retry loop — executed locally in 0 tokens
for attempt in range(3):
    topo = call("3d/blender/2.topology", mesh=mesh, max_polys=max_polys)
    review = check("3d/blender/2.topology", criteria=f"0 n-gons, <= {max_polys} tris", output=topo)
    if review.ok:
        mesh = topo
        break
    mesh = topo

# Materials and lighting run at the same time
materials, lights = parallel(
    call("3d/blender/3.materials", mesh=mesh, style=asset),
    call("3d/blender/4.lights", mesh=mesh, mood="three-point studio"),
)

# Ask a human before kicking off an expensive 4K render
if gate(f"Approve materials & lighting for '{asset}' before 4K render?"):
    call("3d/blender/5.rendering", materials=materials, lights=lights)
```

Try it right now with zero API keys:

```bash
python3 scripts/arborflow.py run examples/blender-pipeline/skills/3d/blender/asset.flow \
  --adapter mock \
  --mock-script examples/blender-pipeline/demo-retry.json \
  --input asset="mecha helmet" \
  --auto-approve \
  --run-id demo01
```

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

0-token flow ops  : 24
Agent calls       : 8 (cached replays: 0)
Tokens (in / out) : 3,010 / 168
```

And if your laptop sleeps or an API call fails halfway through? Resume from the checkpoint — already-finished steps replay in **0 tokens**:

```bash
arborflow run examples/blender-pipeline/skills/3d/blender/asset.flow --resume demo01
# Agent calls: 0 (cached replays: 8) | Tokens (in / out): 0 / 0
```

---

## Why I built this

Once you have more than 10–15 agent skills, two things break fast:

1. **`AGENTS.md` / `CLAUDE.md` turns into a junk drawer.** Every new session pays to load Blender rules when you're fixing a SQL query, and React rules when you're touching Docker. Attention gets diluted and instructions start colliding.
2. **Prose workflows are flaky and wasteful.** Telling an LLM *"repeat step 2 until it passes, then do 3 and 4, and ask me before 5"* means the model re-reads the entire loop every turn, occasionally skips checks, and loses state if the session drops.

ArborFlow solves both with three boring, reliable primitives:
- **A folder tree with inherited rules** — `arborflow sync` inlines your global `always-on/` rules (so the agent never forgets them) and compiles a tiny branch index into `AGENTS.md`, `CLAUDE.md`, and `.cursor/rules/arborflow.mdc`.
- **Domain-adapted `_brief.md` files** — automatically compiled for every multi-skill branch (`creative`, `engineering`, `ops`, `data`, `docs`) so an agent gets branch rules + holistic direction + skill overview in **one single read**, avoiding sequential tunnel vision.
- **A sandboxed `.flow` runner** — parsed with Python's `ast` module (no `import`, no `exec`, hard loop caps). Each `call()` sends *only* that skill's `SKILL.md` + inherited `_always.md` rules.

---

## Install in 10 seconds

### The easiest way: tell your AI agent
This repo includes a top-level [`SKILL.md`](SKILL.md) with a complete authoring guide and a zero-install script. Just tell Claude Code, Cursor, Codex, or Antigravity:

> **Install this skill: `https://github.com/RH-Henry/arborflow`**

Your agent will know how to audit your existing skills, reorganize them into a tree, write `.flow` files, lint them, and sync your `AGENTS.md` / `CLAUDE.md`.

### Or install the CLI directly
```bash
pip install git+https://github.com/RH-Henry/arborflow.git
```

### Or clone and run with zero install
```bash
git clone https://github.com/RH-Henry/arborflow.git
python3 arborflow/scripts/arborflow.py --help
```

---

## Real numbers (reproduce them yourself)

Run `arborflow stats` on the two bundled examples:

```bash
python3 scripts/arborflow.py stats --root examples/blender-pipeline/skills
python3 scripts/arborflow.py stats --root examples/studio-workspace/skills
```

| Example | What's inside | Flat `AGENTS.md` | ArborFlow router | Saved |
| :--- | :--- | ---: | ---: | ---: |
| [`examples/blender-pipeline`](examples/blender-pipeline) | 5 skills, 1 `.flow`, 2 rules | ~1,197 tokens | **~336 tokens** | **-71.9%** |
| [`examples/studio-workspace`](examples/studio-workspace) | 13 skills (3D, Backend, Frontend, DevOps), 2 `.flow`, 3 rules | ~3,105 tokens | **~609 tokens** | **-80.4%** |

The savings compound inside loops: in a flat 13-skill setup, an 8-turn retry loop re-sends ~3,105 tokens of catalog every turn (~24,840 tokens of overhead). Running the same 8 calls through ArborFlow's 0-token runtime sends **3,010 input tokens total**.

---

## Live Benchmark: 24 Fresh Agents on a 35-Skill Repo

We benchmarked **ArborFlow (`7a0a015`)** head-to-head against a **Flat `AGENTS.md`** containing the exact same 35 skills + 8 rules verbatim (`~1,701` vs `~15,779` estimated startup tokens, **-89.2%**).

- **Setup**: **24 virgin, zero-context agents** (`n = 3` A/B pairs × 4 scenario families, strict A→B / B→A alternation, **Helium Medium**, Ubuntu 24.04 VM, Blender 4.0.2 Cycles CPU, `pytest 9.2`).
- **Zero hints**: realistic user prompts with **no mention** of `AGENTS.md`, `skills/`, `_brief.md`, or ArborFlow.
- **Strict measurement**: `measured` = real wall-clock time, `pytest`/AST/hidden-test scores, geometry audits, and human double-blind picks; `estimated` = token counts (`chars // 4`).

| Scenario (`n = 3` pairs each) | Context read *(est.)* | Wall-clock median *(meas.)* | Quality / Outcome *(meas.)* | Autonomous routing *(meas.)* |
| :--- | :---: | :---: | :---: | :---: |
| **S1 — Repo workflow**<br>*(FastAPI CRUD + pytest)* | **5,542** vs 15,779<br>(**-64.9%**) | **67.0 s** vs 77.0 s<br>(**-10.0 s / -13%**) | **5/5** AST both<br>100% pytest green | **3/3** `_brief.md`<br>1.00 recall / 1.00 prec. |
| **S2 — Prompt-given workflow**<br>*(4-step bugfix + 4 hidden tests)* | **5,683** vs 15,779<br>(**-64.0%**) | 74.0 s vs **70.0 s**<br>*(avg: 69.7 s vs 70.3 s)* | **4/4** hidden tests both<br>diff: 263 L vs **244 L** | **3/3** `_brief.md` + `fix.flow`<br>1.00 recall / 0.89 prec. |
| **S3 — Vague multi-domain prompt**<br>*(Prod billing webhook, no steps given)* | **7,340** vs 15,779<br>(**-53.5%**) | **78.0 s** vs 91.0 s<br>(**-13.0 s / -14%**) | **8/8** prod checks both<br>100% pytest green | **3/3** dual `_brief.md` *(API + DevOps)*<br>1.00 recall / 1.00 prec. |
| **S4 — Creative 3D Cycles**<br>*(Double-blind human vote, 3 scenes)* | **5,002** vs 15,779<br>(**-68.3%**) | 352 s vs 339 s<br>*(parallel, indicative)* | **ArborFlow wins 2–1** *(close)*<br>0 n-gons & 0 violations both | **3/3** `_brief.md` + `asset.flow` |

### Key takeaways (including what broke first — and how we fixed it)
- **100% spontaneous adoption (`12/12`)**: without a single hint in the user prompt, every ArborFlow agent read `_brief.md` first — including on **S3**, where all 3 agents independently planned across **two domains** (`backend/api` + `devops/cloud`) with `1.00` recall and `1.00` precision.
- **Why `_brief.md` mattered (v2.1 → v3)**: in an earlier benchmark before `_brief.md` existed, ArborFlow had a **`+15 s` latency penalty** on S1 (sequential file reads) and lost **0–3** in double-blind 3D renders (sequential tunnel vision across `1.modeling → 5.rendering`). Compiling domain-adapted `_brief.md` + parallel-read hints in `7a0a015` flipped S1 to **-10.0 s faster** and S4 to **2–1** (winning Canyon & Iceland, close loss on Highlands).
- **Crash recovery verified**: injecting `exit 1` and `SIGKILL` at step 4/6 of a 6-step `.flow` never poisoned the checkpoint; `--resume` replayed steps 1–3 in **0 tokens** (`cached_replays = 3`) and finished cleanly.

### Honest trade-offs (when Flat still ties or wins)
- **Explicit prompt-dictated workflows (S2)**: when the user already spells out every step in the prompt, both arms hit `4/4` on hidden tests and nearly identical average speed (`69.7 s` vs `70.3 s`), with Flat slightly ahead in median (`70 s` vs `74 s`) and diff size (`244` vs `263` lines). ArborFlow still cut context by **-64.0%**.
- **Quality ceiling at 35 skills**: on Helium Medium with 35 skills (~15.8k flat tokens), both arms maxed out the code rubrics (`5/5` S1, `4/4` S2, `8/8` S3). At this scale, ArborFlow's net advantage is **token reduction (-53% to -68%), lower latency on S1/S3, clean multi-domain routing, and creative coherence via `_brief.md`**.
- **When NOT to bother**: if your repo only has 2–5 tiny skills and no multi-step loops, a plain `AGENTS.md` is simpler and fine. ArborFlow pays off once you cross ~10–15+ skills, need cross-agent sync (`AGENTS.md` + `CLAUDE.md` + Cursor), or run repeatable workflows via `arborflow run`.

<details>
<summary>Earlier single-run field test renders (<code>n = 1</code>, Patagonia sunrise, Blender 4.0 Cycles)</summary>

| Run A — ArborFlow Project (Blind, `n = 1`) | Run B — Flat `AGENTS.md` Project (Control, `n = 1`) |
| :---: | :---: |
| ![Patagonia sunrise rendered in Blender 4.0 Cycles with ArborFlow](docs/assets/patagonia_arborflow.png) | ![Patagonia sunrise rendered in Blender 4.0 Cycles with flat AGENTS.md](docs/assets/patagonia_flat.png) |

*13-skill studio project, `-77.1%` startup tokens (`616` vs `2,689`), `-13.4%` wall-clock time (`577 s` vs `666 s`), 0 n-gons on both. Run B had slightly more cinematic framing/reflection — which inspired the v3 `3d/blender/_brief.md` upgrade above.*

</details>

---

## What's different from flat `AGENTS.md` or `SKILL.md`?

| | Flat `AGENTS.md` | Flat `skills/*` | **ArborFlow** |
| :--- | :---: | :---: | :---: |
| Startup context stays tiny at 50+ skills | No | Partial | **Yes (branch router)** |
| Permanent rules never forgotten (`always-on/` + `_always.md`) | Manual | No | **Inlined + inherited** |
| Holistic branch context in 1 read (`_brief.md`) | No | No | **Auto-compiled by domain** |
| Control flow (`for`, `while`, `if`, variables) in 0 tokens | No | No | **Yes (`.flow` runtime)** |
| Parallel steps & human approval gates | Prose only | No | **`parallel()` & `gate()`** |
| Resume after crash without paying twice | No | No | **`--resume <run_id>`** |
| CI linter (broken links, cycles, infinite loops) | No | No | **`arborflow check`** |
| Sync `AGENTS.md`, `CLAUDE.md`, and Cursor from one tree | Manual | Manual | **`arborflow sync`** |

---

## CLI Cheat Sheet

```bash
arborflow init --root skills                                    # Scaffold a project skill tree (or --global for all projects)
arborflow add <url-or-path> --into 3d/blender                   # Install a skill into a branch, lint & auto-sync
arborflow check --root skills                                   # Static linter (CI-ready, exit 1 on errors)
arborflow stats --root skills                                   # Measure flat vs tree token savings
arborflow sync --root skills --targets agents,claude,cursor     # Update AGENTS.md, CLAUDE.md, Cursor safely
arborflow graph --root skills                                   # ASCII tree with per-skill token counts
arborflow graph --flow path/to/asset.flow                       # Auto-generated Mermaid flowchart
arborflow run path/to/asset.flow --adapter dry-run              # Preview prompts & token costs (0 calls)
arborflow run path/to/asset.flow --adapter claude --max-calls 20 --max-tokens 80000
arborflow run path/to/asset.flow --adapter claude --continuous  # Explicitly allow unbounded continuous loops
arborflow run path/to/asset.flow --adapter codex
arborflow run path/to/asset.flow --adapter gemini
arborflow run path/to/asset.flow --adapter custom --cmd "my-cli {prompt}"
```

---

## `.flow` Language Quick Reference

`.flow` is a **sandboxed subset of Python** (no `import`, no `eval`/`exec`, no `_dunder` access, configurable loop/call/token caps: defaults `max_calls=25`, `max_tokens=100,000`, `max_loop_iters=50`; pass `--continuous` for explicit continuous-improvement loops).

- **0-token control flow**: untyped variables, `f"..."`, lists, dicts, math, `if`/`elif`/`else`, `for`, `while`, `break`, `continue`, `return`, `input("key", default)`, `use("rule.md")`, `gate("Approve?")`, `log("...")`, `run_flow("sub.flow")`, `shell("cmd")` *(opt-in via `--allow-shell`)*.
- **Agent calls with per-step model routing**:
  - `res = call("domain/skill", tier="pro", effort="high", **inputs)` → returns `Result` (`.ok`, `.text`, `.data`)
  - `verdict = check("domain/skill", criteria="...", tier="fast", **inputs)` → returns `Result` with `.ok` (`PASS`/`FAIL`)
  - `a, b = parallel(call(..., adapter="claude", model="opus"), call(..., adapter="gemini", model="gemini-2.5-flash"))` → runs calls concurrently
  - Portable `tier` mapping: `fast` (`haiku` / `gpt-5-mini` / `gemini-2.5-flash-lite`), `balanced` (`sonnet` / `gpt-5-codex` / `gemini-2.5-flash`), `pro` (`opus` / `gpt-5.2-codex` / `gemini-2.5-pro`).
- **Built-in pure helpers**: `range`, `len`, `str`, `int`, `float`, `bool`, `min`, `max`, `abs`, `round`, `lower`, `upper`, `strip`, `contains`, `join`, `split`, `get`.

Full AI authoring instructions live in [`SKILL.md`](SKILL.md).

---

## Development

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

MIT License — PRs, issues, and workflow templates welcome.
