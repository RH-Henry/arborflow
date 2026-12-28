# ArborFlow Benchmark Protocol (Zero-Cheat Standard)

This protocol defines how to run reproducible, fair benchmarks of **ArborFlow** for submission via Pull Request into `benchmarks/<model-slug>/`.

---

## 1. Zero-Cheat Rules
1. **Strict labeling**: always mark every number as `measured` (real API JSON usage, wall-clock seconds, `pytest`/AST/hidden-test scores, blind human picks) or `estimated` (`chars // 4`). Never fabricate or extrapolate missing numbers.
2. **Fresh isolated runs**: every run executes in a clean directory with **zero shared conversation history** and the **exact same model** across arms.
3. **Alternating order**: odd repetitions run `A → B` (or `A → B → C`); even repetitions reverse order to neutralize rate-limit or warm-cache drift.
4. **Zero hints in user prompts**: never mention `AGENTS.md`, `skills/`, `_brief.md`, or `ArborFlow` in the user task prompt.
5. **Full honesty**: report every failure, regression, or scenario where a baseline ties or outperforms ArborFlow.

---

## 2. Comparison Arms (2-Arm or 3-Arm)

Build a 35-skill, 6-domain repo (`3d/blender` [5], `backend/api` [6], `frontend/react` [6], `devops/cloud` [6], `data/sql` [6], `docs/writing` [6]) with 2 `always-on/` rules, 6 `_always.md` branch rules, and 3 `.flow` workflows (`arborflow check` = 0 errors, 0 warnings):

- **Arm A / F — ArborFlow Full**: compiled via `arborflow sync --router-mode full` (compact `AGENTS.md` / `CLAUDE.md` router + domain-adapted `_brief.md` + inherited `_always.md` + `.flow` workflows).
- **Arm B — Flat `AGENTS.md` / `CLAUDE.md`**: all 35 skills + 8 rules concatenated verbatim into a single root instruction file (no `skills/` folder).
- **Arm C / N — Native Lazy Skill Loading *(recommended baseline)***: place the exact same 35 skills as flat native skills in the platform's built-in skill directory (e.g., `.claude/skills/`, `.agents/skills/`, `.cursor/rules/`, or Antigravity `<skills>`) with global rules in root `AGENTS.md` — **no `_brief.md`, no hierarchical branch `_always.md` inheritance, no `.flow` 0-token orchestration**.
- **Arm H — Hybrid *(recommended for native-catalog hosts like Codex ≥ 0.176)***: keep the exact same 35 skills in the platform's native skill catalog **plus** `arborflow sync --router-mode hybrid` — zero double-indexing of leaf `SKILL.md` files, retaining `always-on/` rules, domain-adapted `_brief.md` + inherited `_always.md` rules, and `.flow` 0-token orchestration.

---

## 3. Scenario Families (`n = 3` repetitions per arm)

| Scenario | What it tests | Primary objective metrics |
| :--- | :--- | :--- |
| **S1 — Repo workflow** | FastAPI `/v1/bookmarks` CRUD + `pytest` when a workflow already exists in the repo | API tokens (`input`, `cached`, `uncached`, `output`, `reasoning`), wall time, AST `0/5`, `pytest` pass |
| **S2 — Given workflow + hidden tests** | 4-step audit/fix loop on buggy `app.py` graded against **4 hidden acceptance tests** | Hidden test score (`0/4`), non-regression (`1/1`), diff size, API tokens, wall time |
| **S3 — Vague multi-domain prompt** | Open-ended production billing webhook (`webhook.py`) with no steps given | Spontaneous multi-domain routing (`backend/api` + `devops/cloud`), `0/8` functional checks, API tokens, wall time |
| **S4 — Creative 3D (optional, double-blind)** | 3 headless Blender Cycles landscapes (`960×540`, 40 samples, AgX) | Blind human vote (randomized `candidat_1`/`candidat_2`), 0 n-gons, naming rules, tokens |
| **S5 — Deterministic `.flow` orchestration *(A vs C/B)*** | Multi-step retry loop + `parallel()` + crash (`exit 1` / `SIGKILL`) + `--resume` | Total tokens across retries, 0-token replay count on `--resume`, checkpoint integrity |
