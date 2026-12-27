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

ArborFlow solves both with two boring, reliable primitives:
- **A folder tree with inherited rules** — `arborflow sync` inlines your global `always-on/` rules (so the agent never forgets them) and compiles a tiny branch index into `AGENTS.md`, `CLAUDE.md`, and `.cursor/rules/arborflow.mdc`.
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

## Blind A/B Field Test (Single Run, `n = 1` — Real Renders & Honest Trade-offs)

To test ArborFlow without cherry-picking, we ran **one single blind A/B trial (`n = 1`, not yet a statistical benchmark)** using **two identical, fresh, zero-context Antigravity agent sessions** (same underlying model, same Ubuntu 24.04 VM, headless Blender 4.0.2 Cycles CPU) given the **exact same prompt** (*create and render a realistic Patagonian sunrise landscape, 960×540, 48 adaptive samples*) inside two copies of the **same 13-skill studio project**:

- **Run A (Blind — ArborFlow project)**: `AGENTS.md` compiled by `arborflow sync` (~616 tokens) + `skills/` tree. **Zero mention of ArborFlow in the prompt.**
- **Run B (Control — Flat project)**: all 13 skills + rules concatenated flat into `AGENTS.md` (~2,689 tokens). ArborFlow explicitly forbidden.

| Run A — ArborFlow Project (Blind) | Run B — Flat `AGENTS.md` Project (Control) |
| :---: | :---: |
| ![Patagonia sunrise rendered in Blender 4.0 Cycles with ArborFlow](docs/assets/patagonia_arborflow.png) | ![Patagonia sunrise rendered in Blender 4.0 Cycles with flat AGENTS.md](docs/assets/patagonia_flat.png) |

### Measured results (`n = 1`)

| Metric | Run A (**ArborFlow**) | Run B (**Flat**) | Delta |
| :--- | ---: | ---: | :--- |
| Agent & runtime | Fresh Antigravity agent (same model) | Fresh Antigravity agent (same model) | Identical |
| Spontaneous branch routing (no hint) | **Yes** (`3d/blender/*` + `asset.flow`; 8 unrelated skills skipped) | No (all 13 loaded) | **100% automatic** |
| Startup `AGENTS.md` *(measured)* | **616 tokens** | 2,689 tokens | **-77.1%** |
| Total project skill context read *(measured)* | **1,750 tokens** | 2,689 tokens | **-34.9%** |
| Generated script (`build_patagonia.py`) *(measured)* | 1,189 lines (~11,811 tok) | 1,281 lines (~12,166 tok) | **-2.9%** |
| Total wall-clock time *(measured)* | **9m 37s** (577 s) | 11m 06s (666 s) | **-13.4%** |
| Pure LLM time excluding Cycles renders *(estimated)* | **~467 s** | ~533 s | **-12.4%** |
| Thinking tokens *(estimated at ~65 tok/s, ±20%)* | **~15,000 tok** | ~18,650 tok | **~-19%** |
| Output quality (both audited at 0 n-gons) | Equally realistic (rich foreground tussocks, crisp spires) | Equally realistic, slightly more cinematic framing/reflection | **Same overall quality** |

### Honest takeaways (including when NOT to use ArborFlow)
- **Single trial caveat (`n = 1`)**: this is one controlled observation, not a statistically significant benchmark yet — a broader multi-run, multi-domain test suite is planned.
- **Same overall output quality**: personally, I find **Run B's render slightly more cinematic** (stronger lake reflection and framing), while **both are equally realistic** — confirming that trimming 77% of startup context and skipping 8 unrelated skills did **not** degrade output quality or rule adherence (`GEO_`/`MAT_`/`LGT_`/`CAM_`, 0 n-gons, preview-first).
- **You need `arborflow sync` in the repo**: in an earlier blind test inside an *empty* folder with no `AGENTS.md` router, the agent didn't magically invoke ArborFlow on a one-shot task — it just called the direct Blender skill. ArborFlow activates naturally once your repo has a synced `AGENTS.md` / `CLAUDE.md` router or a `.flow` pipeline.
- **When NOT to bother**: if your project only has 2–3 tiny skills and no multi-step loops, a plain `AGENTS.md` is simpler and fine. ArborFlow pays off once you cross ~10–15+ skills, need cross-agent sync (`AGENTS.md` + `CLAUDE.md` + Cursor), or run repeatable multi-step/retry workflows via `arborflow run`.

---

## What's different from flat `AGENTS.md` or `SKILL.md`?

| | Flat `AGENTS.md` | Flat `skills/*` | **ArborFlow** |
| :--- | :---: | :---: | :---: |
| Startup context stays tiny at 50+ skills | No | Partial | **Yes (branch router)** |
| Permanent rules never forgotten (`always-on/` + `_always.md`) | Manual | No | **Inlined + inherited** |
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
