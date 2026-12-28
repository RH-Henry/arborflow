---
name: arborflow
description: Organize scattered LLM skills into a hierarchical folder tree (project-scoped or global via `--global`), automatically place and optimize newly installed skills via `arborflow add`, compile minimal AGENTS.md / CLAUDE.md / Cursor routers, and draft or execute 0-token Python-like .flow workflows with per-step model/tier routing (`tier="fast|balanced|pro"`, `model=`, `adapter=`) and anti-burn safety caps (`--max-calls`, `--max-tokens`, `--continuous`). Use when planning complex multi-step tasks, organizing skills, installing/adding a new skill, reducing AGENTS.md or CLAUDE.md bloat, or running an ArborFlow pipeline.
---

# ArborFlow — Skill Tree Organizer, Planner & 0-Token Workflow Runtime

Use this skill in **three situations**:
1. **During planning**: Turn a complex multi-step plan into a clean, inspectable `.flow` pipeline (choosing `tier="pro"` for hard reasoning steps, `tier="fast"` for lightweight checks, `parallel()` for independent work, and `gate()` for human sign-off).
2. **Organizing skills (project or global)**: Structure flat instructions into `skills/` (for one project) or `~/.arborflow/skills/` (with `--global` for all projects) and sync compact routers to `AGENTS.md`, `CLAUDE.md`, and Cursor.
3. **Installing/updating skills & executing workflows**: Run `arborflow add`, `check`, `sync`, `stats`, and `run` with anti-burn caps (`--max-calls 25`, optional `--max-tokens N`, or `--continuous` when explicitly requested).

Zero external dependencies (pure Python 3.10+ stdlib). Run the bundled CLI via:

```bash
python3 scripts/arborflow.py <command>
# or, if installed via pip:
arborflow <command>
```

---

## Automatic Rule: Whenever a New Skill Is Installed or Created

Every time you install a skill from GitHub/local disk or author a new skill inside a project (or globally with `--global`):
1. **Place it into the right domain branch** using `arborflow add`:
   ```bash
   python3 scripts/arborflow.py add <github-url-or-local-path> --into <domain/context> --root skills
   # Or globally for all projects:
   python3 scripts/arborflow.py add <github-url-or-local-path> --into <domain/context> --global
   ```
   This automatically copies the skill, validates it (`check`), updates `AGENTS.md` / `CLAUDE.md` / `.cursor/rules/arborflow.mdc` (`sync`), and reports the new context token savings.
2. **If a skill was created manually**, always run `check` and `sync` right after:
   ```bash
   python3 scripts/arborflow.py check --root skills && python3 scripts/arborflow.py sync --root skills
   ```
3. **If it belongs to a multi-step pipeline**, wire it into the folder's `.flow` file (or create one).

---

## Per-Step Model Routing & Anti-Burn Guardrails
- **Tiered model routing per call**: Pass `tier="fast" | "balanced" | "pro"`, `model="<exact-id>"`, `adapter="claude|codex|gemini"`, or `effort="low|medium|high"` to `call()` / `check()`:
  ```python
  plan = call("3d/blender/1.modeling", asset=asset, tier="pro", effort="high")
  ok = check("3d/blender/2.topology", criteria="0 n-gons", output=plan, tier="fast")
  ```
- **Anti-burn safety caps (on by default)**:
  - `--max-calls 25` (default) stops cleanly and saves a checkpoint before burning quota; pass `--max-tokens N` if you also want a hard token cap.
  - Pass `--continuous` (or `--max-calls 0`) **only** when the user explicitly requests a continuous-improvement loop.

---

## Core Architecture

```text
skills/
├── always-on/                  # Global permanent rules (inherited by every call)
│   └── core-rules.md
└── <domain>/
    └── <tool-or-context>/
        ├── _always.md          # Optional branch-scoped permanent rules
        ├── <pipeline>.flow     # Optional 0-token executable workflow
        ├── 1.<step>/SKILL.md   # Focused leaf skill with YAML frontmatter
        └── 2.<step>/SKILL.md
```

**Design rules:**
1. **Max depth <= 4** (`skills/<domain>/<context>/<step>/SKILL.md`). Never bury skills deeper.
2. **Always include YAML frontmatter** (`name` and `description`) in every `SKILL.md` so routers stay accurate.
3. **Rule inheritance**: Files in `skills/always-on/*.md` apply everywhere; `_always.md` applies to its folder and all descendants.
4. **Domain-adapted branch briefs (`_brief.md`)**: By default, `arborflow sync` compiles a single `_brief.md` for every multi-skill branch (`>= 2` skills) — combining branch `_always.md` rules, a non-exhaustive pointer map (prioritizing normative bullets and optional `must:` / `key_rules:` YAML frontmatter), and a **tailored global direction** adapted to the branch type (`creative`, `engineering`, `ops`, `data`, `docs`; override or disable via `mode: creative|engineering|ops|data|docs|none` in `_always.md`). Remove the `<!-- arborflow:branch-brief ... -->` marker to preserve hand-authored `_brief.md` edits across syncs.
5. **Avoid double-indexing with native loaders**: Use `--router-mode hybrid` (or `--router-mode branches`) when Codex/Claude/Cursor already index leaf `SKILL.md` files natively, and optionally cap router size with `--router-budget <tokens>` (`always-on/` rules are never dropped).
6. **Never dump skill bodies into `AGENTS.md` / `CLAUDE.md`**. Keep only the compact ArborFlow managed block generated by `arborflow sync`.

---

## Step-by-Step Procedure: Organizing Existing Skills

1. **Audit existing instructions**:
   Scan `AGENTS.md`, `CLAUDE.md`, `.cursor/rules/`, `.claude/skills/`, and `.agents/skills/`.
2. **Separate permanent rules from situational skills**:
   - Rules that apply to *every* task go into `skills/always-on/<topic>.md`.
   - Rules specific to a domain/tool (e.g. Blender conventions, React style) go into `skills/<domain>/<tool>/_always.md`.
   - Task-specific procedures become `skills/<domain>/<tool>/<skill>/SKILL.md`.
3. **Author `.flow` files for multi-step pipelines**:
   Whenever a folder represents a repeatable sequence, loop, or branching workflow, write a `.flow` file next to those skills (see DSL reference below).
4. **Validate with the static linter**:
   ```bash
   python3 scripts/arborflow.py check --root skills
   ```
   Fix any broken skill paths (`AF102`), external symlink rejections (`AF104`), unbounded loops (`AF101`), or missing descriptions (`AF001`).
5. **Compile minimal routers & measure token savings**:
   ```bash
   python3 scripts/arborflow.py sync --root skills --targets agents,claude,cursor
   python3 scripts/arborflow.py stats --root skills
   ```
6. **Verify execution (0-token control flow)**:
   ```bash
   python3 scripts/arborflow.py run skills/<path>/<name>.flow --root skills --adapter mock --auto-approve
   ```

---

## Workflow Authoring Guide (How to Program `.flow` Files)

`.flow` uses an **AST-sandboxed subset of Python** executed in **0 tokens** *(DSL sandbox, not OS isolation — use containers/VMs/CLI sandboxes to isolate downstream agent CLIs or opt-in `shell()` commands)*. Only `call()`, `check()`, and `parallel()` invoke an LLM agent (injecting *only* the target `SKILL.md` + inherited `always-on/` and `_always.md` rules).

### 1. Allowed Primitives

| Primitive | Tokens | Purpose & Return Value |
| :--- | :---: | :--- |
| `x = input("name", default)` | 0 | Read CLI `--input name=val` or fallback default |
| `use("path/to/rule.md")` | 0 | Attach an extra `.md` rule file inside allowed roots for subsequent calls |
| `res = call("domain/skill", k=v, cwd="...")` | LLM | Run agent with ONLY that skill + inherited rules. Returns `AgentResult` |
| `verdict = check("domain/skill", criteria="...", target=x)` | LLM | Fail-closed verification: `verdict.ok` is `True` **only** when output starts with `PASS` |
| `a, b = parallel(call(...), call(...))` | LLM | Concurrent calls; preserves sibling checkpoints on partial failure; serializes shared live `cwd` by default |
| `if gate("Approve?"):` | 0 | Pause for human confirmation (`True`/`False`; fails closed on EOF; invalidated if upstream/prompt changes) |
| `log(f"Step done: {x}")` | 0 | Print progress log |
| `shell("cmd")` | 0 | Run local shell command (opt-in via `--allow-shell`, skipped in `dry-run`, checkpointed on resume); returns `AgentResult` |
| `run_flow("other.flow", k=v)` | 0 | Invoke a nested `.flow` file inside allowed roots and capture its `return` value |

### 2. Accessing `AgentResult` & Safe Helpers (0 Tokens)
- Every `call()`, `check()`, and `shell()` returns an `AgentResult` with attributes:
  - `res.ok` (`bool`), `res.text` (`str`), `res.data` (`dict`), `res.tokens_in` (`int`), `res.tokens_out` (`int`).
  - Indexing `res["key"]` reads from `res.data`.
- **Allowed pure helpers** (do NOT call arbitrary methods like `s.lower()` — use the built-in helper functions instead):
  `range`, `len`, `str`, `int`, `float`, `bool`, `min`, `max`, `abs`, `round`, `lower(s)`, `upper(s)`, `strip(s)`, `contains(text, sub)`, `join(sep, items)`, `split(s, sep)`, `get(d, key, default)`.
- **Allowed control flow**: untyped variables, lists, tuples, dicts, f-strings, math/comparisons, `if`/`elif`/`else`, `for`, `while` (always bound with a counter or `break`; hard cap is 50 iterations), `break`, `continue`, `return`.
- **Forbidden (rejected by parser)**: `import`, `def`, `class`, `lambda`, `try/except`, `eval`/`exec`, arbitrary object methods (`x.split()` → use `split(x)`), and `_dunder` attributes.

### 3. Authoring & Verification Checklist
1. Start every `.flow` with a `# One-line description` comment (used in `AGENTS.md` routing tables).
2. Prefer `for attempt in range(3):` + `check(...)` + `if review.ok: break` for refinement loops.
3. Put `gate("...")` before destructive, expensive, or external actions (renders, deploys, sends).
4. Always verify any new `.flow` with:
   ```bash
   python3 scripts/arborflow.py check --root skills
   python3 scripts/arborflow.py run skills/<path>/<name>.flow --root skills --adapter dry-run
   python3 scripts/arborflow.py run skills/<path>/<name>.flow --root skills --adapter mock --auto-approve
   ```

### Example `.flow`

```python
# 3D Blender asset production pipeline
asset = input("asset", "sci-fi crate")
mesh = call("3d/blender/1.modeling", asset=asset)

for attempt in range(3):
    topo = call("3d/blender/2.topology", mesh=mesh)
    review = check("3d/blender/2.topology", criteria="No n-gons, clean loops", output=topo)
    if review.ok:
        break
    mesh = topo

mat, lights = parallel(
    call("3d/blender/3.materials", mesh=mesh),
    call("3d/blender/4.lights", mesh=mesh),
)

if gate("Approve preview before final render?"):
    call("3d/blender/5.rendering", materials=mat, lights=lights)
```

---

## CLI Commands Quick Reference

- `init --root skills` — Scaffold a starter skill tree and demo `.flow`
- `add <src> --into <branch> [--force] [--router-mode full|branches|hybrid] [--router-budget <tokens>]` — Install safely (refuses overwrite without `--force`; rejects escaping symlinks)
- `check --root skills [--allow-root <dir>]` — Lint syntax, type-strict paths, escaping symlinks (`AF104`), loop bounds, cycles, and depth
- `sync --root skills --targets agents,claude,cursor [--router-mode full|branches|hybrid] [--router-budget <tokens>] [--allow-root <dir>]` — Atomically compile `_brief.md` (preserving hand-authored briefs without marker) and update managed routing blocks
- `stats --root skills [--router-mode full|branches|hybrid] [--router-budget <tokens>] [--allow-root <dir>]` — Report flat-vs-tree context token savings
- `graph --root skills [--flow path.flow --format mermaid]` — Render ASCII tree or Mermaid flowchart
- `run path.flow --adapter mock|dry-run|claude|codex|gemini|custom [--resume <run_id>] [--allow-stale-resume] [--allow-root <dir>] [--parallel-policy serialize|fail|allow] [--allow-concurrent-writes]` — Execute workflow with atomic, fingerprinted checkpoints (`dry-run` skips `shell()` and checkpoints)
