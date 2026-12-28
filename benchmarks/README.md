# ArborFlow Benchmarks

Reproducible, zero-cheat benchmarks comparing **ArborFlow** against **Flat `AGENTS.md`** (and **Native lazy `skills/*` loading**), organized by model — **174 fresh isolated runs across 3 models**.

Every submission must strictly separate **`measured`** metrics (real API JSON counters, wall-clock time, `pytest`/AST/hidden-test pass rates, human blind votes) from **`estimated`** metrics (`chars // 4`), and must report honestly where baselines tie or win.

---

## Results by Model (174 Fresh Runs)

| Model | Series & Commit | Runs | Token Savings (A vs Flat B) | Speed (A vs B) | Quality / Outcome | Report |
| :--- | :--- | :---: | :--- | :--- | :--- | :--- |
| **GPT-6 Luna** | **v3.1 Repeated CI95** (`4964a75`, Codex CLI `0.180`) | **78** *(+18 ref)* | **-26.9% uncached** *(mean -33.4%, disjoint 95% CI)*, **-20.1% gross** *(ref: -44.8%)* | **A faster 24/39** *(S1 -8.9%, S3 -11.2%; ref 9/9 -20.9%)* | S1 15/15 tie, S2 10/12 vs 11/12 *(pytest 12/12 vs 11/12)*, S3 B ahead 6–0 (6 ties) | [`gpt-6-luna/v3.1-78-runs-ci95.md`](gpt-6-luna/v3.1-78-runs-ci95.md) |
| **Terra** | **v3.1 Repeated CI95** (`4964a75`, Codex CLI `0.180`) | **48** | **-33.6% uncached** *(mean -37.7%, disjoint 95% CI)*, **-32.7% gross**, **-26.1% reasoning** | **-7.7% overall** *(A faster **17/24**, S2 **-36.6%**)* | S1 9/9 tie, S2 7/9 vs 8/9, **S3 A wins 4–0** (2 ties, `6/8` vs `5/8`) | [`terra/v3.1-48-runs-ci95.md`](terra/v3.1-48-runs-ci95.md) |
| **GPT-6 Luna** | **v3 Initial + 3D S4** (`1451a6d`, Codex CLI `0.178`) | **24** | **-30.0% gross**, **-26.8% uncached**, **S4 -50.8%** *(API measured)* | **S4 -38% faster** *(S1–S3 fixed in `4964a75`)* | S2 median 4/4 vs 3/4, **S4 1W–1L–1T** *(6 real PNGs)* | [`gpt-6-luna/v3-35-skills.md`](gpt-6-luna/v3-35-skills.md) |
| **Helium Medium** | **v3 Full + 3D S4** (`7a0a015`, Antigravity VM) | **24** | **-53.5% to -68.3%** context read *(est.)*, **-89.2%** startup | **S1 -13%**, **S3 -14%** | S1–S3 parity (`5/5`, `4/4`, `8/8`), **S4 2–1 (A wins)** | [`helium-medium/v3-35-skills.md`](helium-medium/v3-35-skills.md) |

*Want to add Claude Sonnet/Opus, Gemini Pro/Flash, Qwen, DeepSeek, or a 3-arm comparison against native lazy skill loading? See below!*

---

## Commit & Test Suite Matrix

| ArborFlow Commit | Unit Tests | Live LLM Benchmarks Run on This Commit |
| :--- | :---: | :--- |
| **`7a0a015`** | 29 passed | Helium Medium v3 (24 runs, incl. 3D S4 double-blind) |
| **`1451a6d`** | 29 passed | GPT-6 Luna v3 initial (24 runs, incl. 3D S4 double-blind PNGs) |
| **`4964a75`** | 29 passed | GPT-6 Luna v3.1 (78 CI95 + 18 ref runs) & Terra v3.1 (48 CI95 runs) |
| **`5e1b5c6`** | 36 passed | Security & reliability hardening (unit & regression tests only — no retroactive live LLM run) |
| **Hybrid router release (latest `main`)** | **40 passed** | Unit & regression tests only (`--router-mode`, `--router-budget`, normative briefs) — **no retroactive live LLM benchmark claimed** |

---

## How to Contribute a Benchmark (PR Guide)

Community benchmarks on new models, CLIs, and native skill-loading baselines are **very welcome**!

1. **Read the protocol**: follow [`PROTOCOL.md`](PROTOCOL.md) (supports **2-arm** `ArborFlow vs Flat` and **3-arm** `Native vs ArborFlow Full vs Hybrid`).
2. **Create your model folder**: add your report under:
   ```text
   benchmarks/<model-slug>/<benchmark-name>.md
   ```
   Example: `benchmarks/claude-sonnet-4/v3-native-skills.md`.
3. **Include required metadata at the top of your report**:
   - Exact model name, CLI/IDE version, OS, CPU/RAM, and ArborFlow commit SHA (`git rev-parse --short HEAD`).
   - Explicit `measured` vs `estimated` tags on every metric.
   - An **Honest Caveats** section listing any failures, slowdowns, or scenarios where Flat / Native tied or beat ArborFlow.
4. **Update the table above** in `benchmarks/README.md` and open a Pull Request!
