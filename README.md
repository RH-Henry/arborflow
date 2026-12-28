# arborflow

[![CI](https://github.com/RH-Henry/arborflow/actions/workflows/ci.yml/badge.svg)](https://github.com/RH-Henry/arborflow/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-zero-brightgreen.svg)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-lightgrey.svg)](LICENSE)

**Deterministic, 0-token agent orchestration — stop paying an LLM to run `for` loops.**

Native skill loaders (`SKILL.md`, `.claude/skills/`, `.codex/skills/`, `.cursor/rules/`) already lazy-load leaf skills, so ArborFlow is designed to **complement them without double-indexing**. Run `--router-mode hybrid` to leave leaf `SKILL.md` discovery to your host tool while keeping ArborFlow's **inherited `_always.md` rules**, **domain-adapted `_brief.md` overviews**, and **0-token Python-like `.flow` runtime** (bounded loops, conditionals, `parallel()` fan-out, human `gate()` approvals, crash-proof `--resume` checkpoints, per-step `fast|balanced|pro` model routing).

- **Deterministic control flow in 0 tokens** — variables, `for`/`while`/`if`, `parallel()`, and `gate()` run locally in Python's AST-sandboxed DSL *(DSL sandbox, not OS isolation)*; your agent (`claude`, `codex`, `gemini`, or any CLI) only wakes up when a step needs intelligence
- **Zero double-indexing with native loaders** — `--router-mode full|branches|hybrid` plus `--router-budget N` adaptive compaction (always preserving `always-on/` rules)
- **Zero dependencies** — pure Python 3.10+ standard library, one source of truth synced to `AGENTS.md`, `CLAUDE.md`, and Cursor
- **Battle-tested across 174 fresh runs & 3 models (95% CIs)** — see commit-tagged reports in [`benchmarks/`](benchmarks/)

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

## Live Benchmark: 174 Fresh Agents Across 3 Models (35-Skill Repo)

> Full per-model reports, raw CI95 charts, and the zero-cheat protocol live in **[`benchmarks/`](benchmarks/)** ([`gpt-6-luna` CI95](benchmarks/gpt-6-luna/v3.1-78-runs-ci95.md) · [`terra` CI95](benchmarks/terra/v3.1-48-runs-ci95.md) · [`helium-medium`](benchmarks/helium-medium/v3-35-skills.md) · [`PROTOCOL.md`](benchmarks/PROTOCOL.md)). PRs for new models and native lazy-skill baselines are welcome!

We benchmarked **ArborFlow** against a **Flat `AGENTS.md`** containing the exact same 35 skills + 8 rules verbatim across **3 models** (`n` up to **78 repeated runs per model**, strict A→B / B→A alternation, **zero hints** in user prompts). **Each row records the exact commit benchmarked** (subsequent releases expand the unit test suite to **36 tests** in `5e1b5c6` and **40 tests** in the hybrid-router release without retroactively claiming re-run live LLM benchmarks):

| Model & Series | Commit *(unit tests)* | Runs | Uncached Input Saved *(med. / mean)* | Gross Input Saved *(med.)* | Wall-Clock Speed *(A vs B)* | Quality Highlights *(measured)* |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **[GPT-6 Luna](benchmarks/gpt-6-luna/v3.1-78-runs-ci95.md)** *(Codex CLI `0.180`, API CI95)* | `4964a75` *(29)* | **78** *(+18 ref)* | **-26.9%** / **-33.4%** *(disjoint 95% CI)* | **-20.1%** *(ref: -44.8%)* | **A faster 24/39** *(S1 -8.9%, S3 -11.2%; ref 9/9 -20.9%)* | S1 `15/15` tie · S2 `10/12` vs `11/12` *(pytest `12/12` vs `11/12`)* · S3 B ahead `6–0` (6 ties) |
| **[Terra](benchmarks/terra/v3.1-48-runs-ci95.md)** *(Codex CLI `0.180`, API CI95)* | `4964a75` *(29)* | **48** | **-33.6%** / **-37.7%** *(disjoint 95% CI)* | **-32.7%** *(reasoning -26.1%)* | **-7.7% overall** *(A faster **17/24**, S2 **-36.6%**)* | S1 `9/9` tie · S2 `7/9` vs `8/9` · **S3 A wins `4–0`** (2 ties, `6/8` vs `5/8`) |
| **[GPT-6 Luna S4](benchmarks/gpt-6-luna/v3-35-skills.md)** *(Codex CLI `0.178`, initial + 3D)* | `1451a6d` *(29)* | **24** | **-26.8%** *(S4 -51.2%)* | **-30.0%** *(S4 -50.8%)* | S4 **-38% faster** *(S1–S3 fixed in `4964a75`)* | S2 median `4/4` vs `3/4` · S4 double-blind `1W–1L–1T` |
| **[Helium Medium](benchmarks/helium-medium/v3-35-skills.md)** *(Ubuntu VM)* | `7a0a015` *(29)* | **24** | **-53.5% to -68.3%** context *(est.)* | **-89.2%** startup | **S1 -13%**, **S3 -14%** | S1–S3 parity (`5/5`, `4/4`, `8/8`) · **S4 double-blind 2–1 (A)** |

> **Real-world Codex CLI discovery:** Flat `AGENTS.md` (58–63 KB for 35 skills) **exceeded Codex CLI's default 32,768-byte instruction limit and got silently truncated** until manually raised to `100,000` bytes. ArborFlow's compiled router is **~6.8 KB** — 5× under the default limit out of the box.

### Measured API Uncached Input Tokens (95% Confidence Intervals, 126 Repeated Runs)

| GPT-6 Luna (`n = 78` runs, `usage_source = api`) | Terra (`n = 48` runs, `usage_source = api`) |
| :---: | :---: |
| ![GPT-6 Luna uncached input 95% CI](benchmarks/gpt-6-luna/assets/luna_uncached_input_tokens_ci95.svg) | ![Terra uncached input 95% CI](benchmarks/terra/assets/terra_uncached_input_tokens_ci95.svg) |

### Real Double-Blind 3D Renders (Headless Blender Cycles CPU)

Across **6 double-blind 3D landscape scenes** (3 on Helium Medium + 3 on GPT-6 Luna, **3W–2L–1T** for ArborFlow, with **-50.8% tokens & -38% wall time** on GPT-6 Luna):

| GPT-6 Luna S4b Canyon — ArborFlow (A, *blind winner*) | GPT-6 Luna S4b Canyon — Flat `AGENTS.md` (B) |
| :---: | :---: |
| ![S4b Canyon rendered in Blender 4.2.1 Cycles with ArborFlow](benchmarks/gpt-6-luna/assets/s4b_canyon_arborflow.png) | ![S4b Canyon rendered in Blender 4.2.1 Cycles with Flat AGENTS.md](benchmarks/gpt-6-luna/assets/s4b_canyon_flat.png) |

*(See all 6 GPT-6 Luna S4 renders in [`benchmarks/gpt-6-luna/v3-35-skills.md`](benchmarks/gpt-6-luna/v3-35-skills.md) and the earlier Patagonia `n = 1` field renders in [`docs/assets/`](docs/assets/).)*

### Key findings & honest trade-offs
- **Statistically solid API token savings (even with ~94% prompt caching)**: across **126 repeated Codex CLI runs**, uncached input 95% CIs are **completely disjoint** on both models — **-26.9% median / -33.4% mean** on GPT-6 Luna (`[17.1k ; 19.0k]` vs `[24.8k ; 29.4k]`) and **-33.6% median / -37.7% mean** on Terra (`[9.8k ; 11.4k]` vs `[16.5k ; 17.6k]`).
- **Faster wall-clock time after `4964a75`**: the earlier `+300 s` anomaly on GPT-6 Luna (`1451a6d`) completely vanished after adding the anti-nested-`arborflow run` guardrail (`445 s` → `169 s` in the v3.1 reference run, winning **9/9 pairs**; **24/39** pairs in the 78-run series; **17/24** pairs on Terra, including **-36.6% on S2**).
- **Model-dependent S3 behavior (vague prompts)**: on **Terra**, ArborFlow **beat Flat 4–0** (2 ties, `6/8` vs `5/8` median) because Flat's 58 KB prompt caused missed timestamp-replay checks (`4/6`). On **GPT-6 Luna**, **Flat edged ArborFlow 6–0** (6 ties, `7/8` vs `6.5/8` median) because A missed the timestamp replay window in 5/12 runs and health endpoint in 3/12 — showing that S3 quality varies by model while token efficiency and deterministic `.flow` orchestration hold across all models.
- **When NOT to bother**: on tiny repos (< 10 skills, no multi-step loops), a plain `AGENTS.md` is simpler and fine.

---

## Static Token Savings (Reproduce Locally)

```bash
python3 scripts/arborflow.py stats --root examples/blender-pipeline/skills
python3 scripts/arborflow.py stats --root examples/studio-workspace/skills
```

| Example | Contents | Flat `AGENTS.md` | Router (`full` / `hybrid`) | Saved (`full` / `hybrid`) |
| :--- | :--- | ---: | ---: | ---: |
| [`examples/blender-pipeline`](examples/blender-pipeline) | 5 skills, 1 `.flow`, 2 rules | ~1,197 tokens | ~417 / **~320 tokens** | -65.2% / **-73.3%** |
| [`examples/studio-workspace`](examples/studio-workspace) | 13 skills (3D, Backend, Frontend, DevOps), 2 `.flow`, 3 rules | ~3,105 tokens | ~734 / **~416 tokens** | -76.4% / **-86.6%** |

---

## Comparison

| Capability | Flat `AGENTS.md` | Native lazy `skills/*` | **ArborFlow (`full` / `hybrid`)** |
| :--- | :---: | :---: | :---: |
| Startup context stays tiny at 35–50+ skills | No | Yes | **Yes (`hybrid` omits leaf double-index)** |
| Permanent rules never forgotten (`always-on/` + `_always.md`) | Manual | Partial | **Inlined + inherited** |
| Holistic branch context in 1 read (`_brief.md`) | No | No | **Auto-compiled (normative rules + `must:`)** |
| Deterministic control flow (`for`, `while`, `if`, vars) in 0 tokens | No | No | **Yes (`.flow` runtime)** |
| Parallel steps & human approval gates | Prose only | No | **`parallel()` & `gate()`** |
| Resume after crash / quota limit without paying twice | No | No | **`--resume <run_id>`** |
| Per-step model & tier routing (`fast` / `balanced` / `pro`) | No | No | **Built-in** |
| CI linter (broken links, cycles, escaping symlinks, loops) | No | No | **`arborflow check`** |
| Sync `AGENTS.md`, `CLAUDE.md`, and Cursor from one tree | Manual | Manual | **`arborflow sync`** |

> **Using Codex (≥ 0.176), Claude Code, or Cursor native skills?** Pass `--router-mode hybrid` to `arborflow sync` (or `add`) so ArborFlow keeps `always-on/` rules, domain `_brief.md` overviews, and `.flow` entrypoints while delegating individual `SKILL.md` listing to your host tool's native catalog (zero double-indexing). Pass `--router-budget <tokens>` for progressive compaction that never drops `always-on/` rules.

---

## Security & Reliability Model

- **AST Sandbox ≠ OS Isolation**: `.flow` AST validation prevents arbitrary Python execution inside the runner (`import`, `eval`, `exec`, dunder attributes, and arbitrary methods are blocked). It does **not** isolate downstream agent CLIs or opt-in `shell()` commands from your OS, filesystem, or network — use containers, VMs, or CLI sandboxes for OS-level isolation.
- **Path confinement & separate resolution**: skills (`call`/`check`), rules (`use`), and sub-workflows (`run_flow`) are resolved by three separate type-strict resolvers confined to `skills/` (or explicit `--allow-root` directories). External paths, `..` traversal, and symlinks resolving outside allowed roots are rejected by default (`PathSecurityError` / linter error `AF104`), and `sync` refuses symlinked output targets escaping the project root.
- **Non-destructive installs**: `arborflow add` stages installations, rejects escaping/broken symlinks and git option-like URLs, and **refuses to overwrite an existing skill directory** unless `--force` is passed (which swaps atomically via a backup with rollback on error).
- **Fail-closed AI validation**: `check()` parses verdicts fail-closed — only an explicit leading `PASS` returns `True`. Empty, ambiguous, or malformed outputs evaluate to `FAIL` (`verdict_status="unparsed_fail_closed"`). Non-interactive `gate()` prompts on EOF also fail closed.
- **Atomic checkpoints, invalidation & sim-vs-real isolation**: checkpoints are written atomically (`mkstemp` + `fsync` + `os.replace`) and store SHA-256 fingerprints over skill content, inherited rules, inputs, model/adapter, and upstream outputs. Changing any input, skill, rule, or upstream result **invalidates both cached step results and prior human `gate()` approvals**. `--resume` rejects modified `.flow` files unless `--allow-stale-resume` is passed, and refuses to mix `simulated` (`mock`/`dry-run`) and live checkpoints. `dry-run` executes no `shell()` commands and writes no checkpoints; `shell()` results are checkpointed on live/mock runs to avoid duplicate replays (external side effects still follow *at-least-once* crash semantics).
- **Parallel safety**: if one branch in `parallel()` fails, all sibling branches that succeed are still checkpointed for `--resume`. Live `call()` steps sharing the same working directory are **serialized by default** (`--parallel-policy serialize`) to prevent concurrent file overwrites; pass distinct `cwd=...` directories per call, `--parallel-policy fail`, or `--allow-concurrent-writes`.

---

## CLI Cheat Sheet

```bash
arborflow init --root skills                                    # Scaffold a project skill tree (or --global)
arborflow add <url-or-path> --into 3d/blender                   # Install safely (refuses overwrite without --force)
arborflow add <url-or-path> --into 3d/blender --force           # Replace an existing skill via staged backup
arborflow check --root skills [--allow-root /shared/skills]     # Static linter (CI-ready; AF104 flags external symlinks)
arborflow stats --root skills [--router-mode full|branches|hybrid] [--router-budget 500]
arborflow sync --root skills --targets agents,claude,cursor     # Compile _brief.md + sync router files atomically
arborflow sync --root skills --router-mode hybrid               # Native-loader mode: no leaf SKILL.md double-index
arborflow sync --root skills --router-budget 450                # Progressive compaction (preserves always-on rules)
arborflow graph --root skills                                   # ASCII tree with per-skill token counts
arborflow graph --flow path/to/asset.flow                       # Auto-generated Mermaid flowchart
arborflow run path/to/asset.flow --adapter dry-run              # Pure simulation (no CLIs, no shell(), no checkpoint)
arborflow run path/to/asset.flow --adapter claude --json-usage --max-calls 20 --max-tokens 80000
arborflow run path/to/asset.flow --adapter claude --resume <id> [--allow-stale-resume]
arborflow run path/to/asset.flow --adapter claude --parallel-policy serialize|fail|allow
arborflow run path/to/asset.flow --adapter claude --allow-concurrent-writes
arborflow run path/to/asset.flow --adapter claude --continuous  # Explicitly allow unbounded continuous loops
arborflow run path/to/asset.flow --adapter codex --json-usage
arborflow run path/to/asset.flow --adapter gemini
arborflow run path/to/asset.flow --adapter custom --cmd "my-cli {prompt}"
```

---

## `.flow` Language Quick Reference

`.flow` is an **AST-sandboxed subset of Python** (DSL sandbox, not OS isolation; no `import`, no `eval`/`exec`, no `_dunder` access; default anti-burn caps: `max_calls=25`, `max_loop_iters=50`, plus opt-in `--max-tokens N`; pass `--continuous` for explicit continuous-improvement loops).

- **0-token control flow**: untyped variables, `f"..."`, lists, dicts, math, `if`/`elif`/`else`, `for`, `while`, `break`, `continue`, `return`, `input("key", default)`, `use("rule.md")`, `gate("Approve?")`, `log("...")`, `run_flow("sub.flow")`, `shell("cmd")` *(opt-in via `--allow-shell`)*.
- **Agent calls with per-step model routing**:
  - `res = call("domain/skill", tier="pro", effort="high", cwd="sub/dir", **inputs)` → returns `Result` (`.ok`, `.text`, `.data`)
  - `verdict = check("domain/skill", criteria="...", tier="fast", **inputs)` → returns `Result` with `.ok` (fail-closed: explicit leading `PASS` only)
  - `a, b = parallel(call(..., adapter="claude", model="opus"), call(..., adapter="gemini", model="gemini-2.5-flash"))` → runs concurrently when safe (checks/distinct `cwd=`/simulated) or serializes shared live `cwd` by default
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

- Browse all model reports in **[`benchmarks/`](benchmarks/)** (organized by model: [`gpt-6-luna`](benchmarks/gpt-6-luna/v3.1-78-runs-ci95.md), [`terra`](benchmarks/terra/v3.1-48-runs-ci95.md), [`helium-medium`](benchmarks/helium-medium/v3-35-skills.md)).
- Follow the zero-cheat **[Benchmark Protocol](benchmarks/PROTOCOL.md)**, add your report under `benchmarks/<model-slug>/`, update `benchmarks/README.md`, and open a Pull Request.

MIT License — PRs, issues, benchmarks, and `.flow` templates welcome.
