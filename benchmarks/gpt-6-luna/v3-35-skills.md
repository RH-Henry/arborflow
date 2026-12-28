# Benchmark Report — GPT-6 Luna (`codex` CLI)

- **Model**: `gpt-6-luna`
- **Runtime**: Codex CLI `0.178.0-alpha.5` (Windows 11 Home `10.0.26300`, AMD Ryzen 7 5800H, 15.3 GiB RAM, Python `3.12.10`, Blender `4.2.1`)
- **ArborFlow commit**: `1451a6d` (includes `7a0a015` domain-adapted `_brief.md` + parallel reads)
- **Repo**: 35 skills (195–218 words each), 8 rules, 3 `.flow` workflows (`arborflow check`: 0 errors, 0 warnings)
- **Runs**: 24 fresh isolated runs (`n = 3` A/B pairs × 4 scenarios, strict A→B / B→A alternation, `usage_source = api`)

---

## Overall Medians (12 runs per arm, `usage_source = api`)

| Metric | ArborFlow (A) — median *(mean; min–max)* | Flat `AGENTS.md` (B) — median *(mean; min–max)* | Delta (A vs B) |
| :--- | ---: | ---: | :---: |
| **Gross input tokens** *(measured)* | **247,796** *(263,164; 188,971–379,170)* | 353,912 *(409,632; 243,595–1,078,739)* | **-30.0%** *(mean -35.8%)* |
| **Cached input tokens** *(measured)* | 232,330 *(246,021; 175,653–361,721)* | 332,605 *(386,898; 218,604–1,049,934)* | **-30.1%** |
| **Uncached input tokens** *(measured)* | **16,034** *(17,143; 12,784–27,569)* | 21,903 *(22,734; 18,432–28,805)* | **-26.8%** |
| **Output tokens** *(measured)* | **4,343** *(4,279; 3,067–5,101)* | 4,887 *(4,904; 4,057–5,793)* | **-11.1%** |
| **Reasoning tokens** *(measured)* | **522** *(541; 198–890)* | 770 *(802; 425–1,260)* | **-32.2%** |
| **Wall-clock seconds** *(measured)* | 349 s *(311 s; 98–466 s)* | **137 s** *(163 s; 109–258 s)* | B faster on S1–S3; **A faster on S4** |

> **Codex CLI 32 KB default limit**: Flat `AGENTS.md` (~63 KB) was silently truncated by Codex CLI's default `32,768`-byte instruction cap and had to be rerun with a manually raised `100,000`-byte cap. ArborFlow's compiled router (~6.8 KB) fit 5× under the default limit.

---

## Per-Scenario Summary (`n = 3` pairs each)

| Scenario | Quality / Tests *(measured)* | Median Gross Input A / B | Median Uncached Input A / B | Median Wall Time A / B |
| :--- | :--- | :---: | :---: | :---: |
| **S1 — Repo workflow** | AST `5/5` all 6 runs, `pytest` 100% green | **325,874** / 361,166 | **17,926** / 20,195 | 437 s / **138 s** |
| **S2 — Given workflow** | Hidden tests: **A `2, 4, 4/4`** (med `4/4`) vs B `2, 3, 4/4` (med `3/4`) | **276,562** / 343,384 | **15,208** / 19,178 | 445 s / **123 s** |
| **S3 — Vague prompt** | Rubric `0/8`: A `6, 7, 7` vs **B `7, 7, 7`** (`pytest` 100% green) | **233,642** / 245,588 | **19,777** / 23,627 | 454 s / **136 s** |
| **S4 — Creative 3D** | Double-blind vote: **A 1, B 1, Tie 1** *(Highlands→B, Canyon→A, Iceland→Tie)* | **232,168** / 471,636 | **13,148** / 26,957 | **149 s** / 240 s |

- **Spontaneous adoption (0 hints)**: `_brief.md` read in **8/9** S1–S3 A runs; `.flow` read in **8/9**; dual-domain S3 routing (`backend/api` + `devops/cloud`) in **2/3**.
- **T4 crash/resume (`--adapter codex --json-usage`)**: confirmed `usage_source = api` and 0-token replay of step 1 on `--resume`.

### S4 Double-Blind Renders (Blender 4.2.1 Cycles CPU, `960×540`, 40 adaptive samples, AgX)

| Scene (Blind Human Vote) | ArborFlow (A) | Flat `AGENTS.md` (B) |
| :--- | :---: | :---: |
| **S4a — Highlands** *(Vote: Flat B)* | ![S4a Highlands ArborFlow](assets/s4a_highlands_arborflow.png) | ![S4a Highlands Flat](assets/s4a_highlands_flat.png) |
| **S4b — Canyon** *(Vote: ArborFlow A)* | ![S4b Canyon ArborFlow](assets/s4b_canyon_arborflow.png) | ![S4b Canyon Flat](assets/s4b_canyon_flat.png) |
| **S4c — Iceland** *(Vote: Tie)* | ![S4c Iceland ArborFlow](assets/s4c_iceland_arborflow.png) | ![S4c Iceland Flat](assets/s4c_iceland_flat.png) |

---

## Honest Caveats & Fixes Triggered
1. **S1–S3 latency spike on A (`~445 s` vs `~135 s`)**: despite using *fewer* input, output, and reasoning tokens, 2/3 of A runs on S1–S3 showed a `+300 s` jump (`min 161–185 s`, `median 437–454 s`). This led to adding an explicit guardrail in `compiler.py` (`2bebf0a`) telling interactive sessions to use `.flow` as a checklist and never spawn nested `arborflow run` subprocesses.
2. **T4 default token cap & Codex cache double-counting**: hitting the old `100,000`-token default cap on T4 uncovered OpenAI `cached_input_tokens` double-counting in `adapters.py`, fixed in `2bebf0a`, followed by removing the default `--max-tokens` cap in `4964a75`.
3. **S4 zero-n-gon check**: none of the 6 `.blend` scenes met `0` n-gons (A/B counts: `8/86`, `320/70`, `12/116`), and S4a A had 2 unprefixed materials.
