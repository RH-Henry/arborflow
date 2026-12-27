# Benchmark Report — Helium Medium (Antigravity VM)

- **Model**: `Helium Medium` (`invoke_subagent`, `TypeName: "self"`, `Model: "inherit"`, 0 external API keys)
- **Runtime**: Ubuntu 24.04 VM, 4 vCPU, 15 GiB RAM, Python `3.12.16`, Blender `4.0.2` (no OpenImageDenoise), `pytest 9.2.0`
- **ArborFlow commit**: `7a0a015` (domain-adapted `_brief.md` + parallel reads)
- **Repo**: 35 skills (176–241 words, avg 199.4), 8 rules, 3 `.flow` workflows (`arborflow check`: 0 errors, 0 warnings)
- **Runs**: 24 fresh isolated runs (`n = 3` A/B pairs × 4 scenarios, strict A→B / B→A alternation)

---

## Per-Scenario Summary (`n = 3` pairs each)

| Scenario | Context Read *(est., `chars//4`)* | Wall-Clock Median *(measured)* | Quality / Outcome *(measured)* | Autonomous Routing *(measured)* |
| :--- | :---: | :---: | :---: | :---: |
| **S1 — Repo workflow** | **5,542** vs 15,779 (**-64.9%**) | **67.0 s** vs 77.0 s (**-10.0 s / -13%**) | **5/5** AST both, 100% `pytest` green | **3/3** `_brief.md` (`1.00 / 1.00`) |
| **S2 — Given workflow** | **5,683** vs 15,779 (**-64.0%**) | 74.0 s vs **70.0 s** *(avg 69.7 vs 70.3 s)* | **4/4** hidden tests both; diff 263 L vs **244 L** | **3/3** `_brief.md` + `fix.flow` (`1.00 / 0.89`) |
| **S3 — Vague prompt** | **7,340** vs 15,779 (**-53.5%**) | **78.0 s** vs 91.0 s (**-13.0 s / -14%**) | **8/8** checks both, 100% `pytest` green | **3/3** dual `_brief.md` (`1.00 / 1.00`) |
| **S4 — Creative 3D** | **5,002** vs 15,779 (**-68.3%**) | 352 s vs 339 s *(parallel, indicative)* | **ArborFlow wins 2–1** *(close)*; 0 n-gons & 0 violations both | **3/3** `_brief.md` + `asset.flow` |

- **Startup router size**: `6,815` bytes (`~1,701` est. tokens) vs `63,116` bytes (`~15,779` est. tokens) → **-89.2%**.
- **Spontaneous `_brief.md` adoption**: **12/12 (100%)** with zero mention of ArborFlow in user prompts.
- **Double-blind S4 breakdown**: Highlands → Flat (B, close), Canyon → **ArborFlow (A, close)**, Iceland → **ArborFlow (A, close)** — flipping a **0–3** loss in v2.1 (before `_brief.md`) to **2–1**.

---

## Honest Caveats
1. **Token counts are `estimated` (`chars // 4`)**: no external API counters were available in this VM (see [`../gpt-6-luna/v3-35-skills.md`](../gpt-6-luna/v3-35-skills.md) for measured API counters with prompt caching).
2. **S2 slight median/diff edge for Flat**: when every step was already dictated in the prompt, Flat was 4s faster in median (`70 s` vs `74 s`, though tied in mean `70.3 s` vs `69.7 s`) and wrote a 19-line shorter `app.py` diff.
3. **Quality ceiling at 35 skills**: both arms maxed out the objective code rubrics (`5/5` S1, `4/4` S2, `8/8` S3).
