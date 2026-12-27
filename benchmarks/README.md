# ArborFlow Benchmarks

Reproducible, zero-cheat benchmarks comparing **ArborFlow** against **Flat `AGENTS.md`** (and **Native flat `skills/*` lazy loading**), organized by model.

Every submission must strictly separate **`measured`** metrics (real API JSON counters, wall-clock time, `pytest`/AST/hidden-test pass rates, human blind votes) from **`estimated`** metrics (`chars // 4`), and must report honestly where baselines tie or win.

---

## Results by Model

| Model | Runtime | Repo | Runs | Token Savings (A vs Flat B) | Quality / Outcome | Report |
| :--- | :--- | :--- | :---: | :--- | :--- | :--- |
| **GPT-6 Luna** | Codex CLI `0.178` (Win 11) | 35 skills | 24 | **-30.0%** gross in, **-26.8%** uncached in, **-32.2%** reasoning *(API measured)* | S1 5/5 tie, **S2 4/4 vs 3/4 (A)**, S3 6-7-7 vs 7-7-7, S4 1W–1L–1T (*-51% tok, -38% time*) | [`gpt-6-luna/v3-35-skills.md`](gpt-6-luna/v3-35-skills.md) |
| **Helium Medium** | Antigravity VM (Ubuntu 24.04) | 35 skills | 24 | **-53.5% to -68.3%** context read *(est.)*, **-89.2%** startup | S1–S3 parity (`5/5`, `4/4`, `8/8`), S1 **-13%** & S3 **-14%** faster, **S4 2–1 (A)** | [`helium-medium/v3-35-skills.md`](helium-medium/v3-35-skills.md) |

*Want to add Claude Sonnet/Opus, Gemini Pro/Flash, Qwen, DeepSeek, or a 3-arm comparison against native lazy skill loading? See below!*

---

## How to Contribute a Benchmark (PR Guide)

Community benchmarks on new models, CLIs, and native skill-loading baselines are **very welcome**!

1. **Read the protocol**: follow [`PROTOCOL.md`](PROTOCOL.md) (supports both **2-arm** `ArborFlow vs Flat` and **3-arm** `ArborFlow vs Flat vs Native Lazy Skills`).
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
