# 🌳 ArborFlow

**Hierarchical Skill Trees + 0-Token Python-Like Workflow Runtime for AI Coding Agents.**

Stop dumping 500 lines of instructions into `AGENTS.md` or `CLAUDE.md` — and stop burning LLM tokens just to execute loops, conditionals, and retries.

- **Hierarchical Skill Tree**: Organize skills into clean domain folders (`always-on/`, `3d/blender/1.modeling/`, …) with automatic rule inheritance (`_always.md`).
- **0-Token Workflow Language (`.flow`)**: Write (or let your AI write) simple Python-like workflows with variables, `if`, `for`, `while`, `parallel()`, and human `gate()`. The deterministic runtime executes all control flow in **0 tokens** and invokes your agent CLI **only** when a `call()` or `check()` runs — injecting *only* the exact `SKILL.md` + inherited rules.
- **One Source of Truth, Multi-Agent Sync**: Compile a tiny managed routing block into `AGENTS.md`, `CLAUDE.md`, and `.cursor/rules/arborflow.mdc` in one command.
- **Static Linter + Crash Resume + Graph Visualizer**: Catch broken skill links and unbounded loops in CI, resume interrupted runs with 0-token checkpoint replay, and visualize your pipelines in ASCII or Mermaid.
- **Zero Dependencies**: Pure Python 3.10+ standard library. Works out of the box with `claude`, `codex`, `gemini`, custom CLI commands, or `--adapter mock` / `--adapter dry-run`.

---

## ⚡ Install in 10 Seconds

### Option 1 — Ask your AI agent directly
Because this repository ships with a top-level [`SKILL.md`](SKILL.md) and zero external dependencies, you can simply tell Claude Code, Cursor, Codex, or Antigravity:

> *"Install this skill: `https://github.com/<your-username>/arborflow`"*

### Option 2 — Install as a CLI (`pip` / `uv`)
```bash
pip install git+https://github.com/<your-username>/arborflow.git
```

### Option 3 — Zero-install (clone & run)
```bash
git clone https://github.com/<your-username>/arborflow.git
python3 arborflow/scripts/arborflow.py --help
```

---

## 🧠 Why ArborFlow?

| Problem with Flat `AGENTS.md` / Markdown Prompts | How ArborFlow Solves It |
| :--- | :--- |
| Every session loads dozens of irrelevant skills (context bloat & drift) | **Compact Tree Router**: `AGENTS.md` / `CLAUDE.md` only holds the tree map + `always-on/` pointer |
| LLM forgets permanent rules or skips step 3 of a pipeline | **Inherited `_always.md` + Deterministic `.flow` Runtime** |
| Running a retry loop in prose re-reads the entire loop every turn | **0-Token Control Flow**: Python-like loops, variables, and branches run locally without LLM tokens |
| Session crashes at step 4/6 → start over and pay twice | **Automatic Checkpointing (`--resume <run_id>`)**: completed calls replay in 0 tokens |
| Maintaining `CLAUDE.md`, `AGENTS.md`, and `.cursor/rules` separately | **`arborflow sync`**: one skill tree, synced everywhere via safe managed blocks |

---

## 🗂️ Example: 3D Blender Asset Pipeline

```text
skills/
├── always-on/
│   └── studio-rules.md          # Inherited by EVERY skill call
└── 3d/
    └── blender/
        ├── _always.md           # Inherited by all Blender skills
        ├── asset.flow           # 0-token executable workflow
        ├── 1.modeling/SKILL.md
        ├── 2.topology/SKILL.md
        ├── 3.materials/SKILL.md
        ├── 4.lights/SKILL.md
        └── 5.rendering/SKILL.md
```

### `skills/3d/blender/asset.flow`

```python
asset = input("asset", "stylized sci-fi crate")
max_polys = input("max_polys", 15000)

mesh = call("3d/blender/1.modeling", asset=asset)

# Zero-token bounded refinement loop
for attempt in range(3):
    topo = call("3d/blender/2.topology", mesh=mesh, max_polys=max_polys)
    review = check(
        "3d/blender/2.topology",
        criteria=f"Zero n-gons, clean quad loops, <= {max_polys} tris",
        output=topo,
    )
    if review.ok:
        mesh = topo
        break
    mesh = topo

# Run Materials and Lights concurrently
materials, lights = parallel(
    call("3d/blender/3.materials", mesh=mesh, style=asset),
    call("3d/blender/4.lights", mesh=mesh, mood="three-point studio"),
)

# Human approval gate before expensive render
if gate(f"Approve materials & lighting for '{asset}' before 4K render?"):
    final = call("3d/blender/5.rendering", materials=materials, lights=lights)
```

### Auto-Generated Mermaid Graph (`arborflow graph --flow ...`)

```mermaid
flowchart TD
    S1(["Start: asset.flow"]) --> CALL2["call: 3d/blender/1.modeling"]
    CALL2 --> LOOP3{"for attempt in range(3)"}
    LOOP3 --> CALL4["call: 3d/blender/2.topology"]
    CALL4 --> CHECK5["check: 3d/blender/2.topology"]
    CHECK5 --> IF6{"review.ok?"}
    IF6 -->|"next"| LOOP3
    LOOP3 --> PAR7["parallel fork"]
    PAR7 --> CALL9["call: 3d/blender/3.materials"]
    PAR7 --> CALL10["call: 3d/blender/4.lights"]
    CALL9 --> JOIN8["parallel join"]
    CALL10 --> JOIN8
    JOIN8 --> IF11{"gate(...)?"}
    IF11 --> CALL12["call: 3d/blender/5.rendering"]
    CALL12 --> E13(["Done"])
```

---

## 🛠️ CLI Commands

```bash
# 1. Scaffold a starter skill tree
arborflow init --root skills

# 2. Validate syntax, skill paths, loop bounds, and circular flows (CI-ready)
arborflow check --root examples/blender-pipeline/skills

# 3. Measure flat-vs-tree context token savings
arborflow stats --root examples/blender-pipeline/skills

# 4. Sync minimal managed routing blocks to AGENTS.md, CLAUDE.md, and Cursor
arborflow sync --root examples/blender-pipeline/skills --targets agents,claude,cursor

# 5. Visualize the skill tree or a .flow graph
arborflow graph --root examples/blender-pipeline/skills
arborflow graph --flow examples/blender-pipeline/skills/3d/blender/asset.flow

# 6. Execute a workflow in 0-token control flow
arborflow run examples/blender-pipeline/skills/3d/blender/asset.flow --adapter mock
arborflow run examples/blender-pipeline/skills/3d/blender/asset.flow --adapter dry-run
arborflow run examples/blender-pipeline/skills/3d/blender/asset.flow --adapter claude --input asset="mecha helmet"

# 7. Resume an interrupted run (completed steps replay in 0 tokens!)
arborflow run examples/blender-pipeline/skills/3d/blender/asset.flow --adapter claude --resume <run_id>
```

---

## 🧩 `.flow` Language Reference

ArborFlow parses `.flow` files with Python's `ast` module into a **strict, sandboxed AST** (no `import`, no `exec`, no arbitrary code execution).

| Construct | Tokens | Description |
| :--- | :---: | :--- |
| `x = value`, `f"..."`, lists, dicts, math | **0** | Simple untyped Python-like variables & expressions |
| `if / elif / else`, `for`, `while`, `break`, `continue`, `return` | **0** | Deterministic control flow with hard safety cap (`max_loop_iters=50`) |
| `input("key", default)` | **0** | Read `--input key=val` passed via CLI |
| `use("path/to/rule.md")` | **0** | Dynamically attach an extra rule file to subsequent calls |
| `gate("Approve?")` | **0** | Interactive human approval prompt (`--auto-approve` for CI) |
| `log("...")` | **0** | Progress output |
| `shell("cmd")` | **0** | Deterministic local command (opt-in via `--allow-shell`) |
| `call("skill/id", **inputs)` | **LLM** | Invoke agent with *only* that `SKILL.md` + inherited rules |
| `check("skill/id", criteria="...", **inputs)` | **LLM** | Verification step returning `Result` with `.ok` (`PASS`/`FAIL`) |
| `parallel(call(...), call(...))` | **LLM** | Run multiple agent calls concurrently via thread pool |
| `run_flow("other.flow", **inputs)` | **0** | Compose nested workflows |

---

## 🔌 Supported Agent Adapters

| Adapter | Flag | Underlying Command |
| :--- | :--- | :--- |
| **Mock** (testing & demos) | `--adapter mock` | Local deterministic stub (optional `--mock-script responses.json`) |
| **Dry Run** (token preview) | `--adapter dry-run` | Prints exact prompt & token count without calling any LLM |
| **Claude Code** | `--adapter claude` | `claude -p <prompt>` |
| **OpenAI Codex CLI** | `--adapter codex` | `codex exec <prompt>` |
| **Gemini CLI** | `--adapter gemini` | `gemini -p <prompt>` |
| **Custom CLI** | `--adapter custom --cmd "my-agent {prompt}"` | Any local or remote wrapper command |

---

## 🧪 Running Tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

---

## 📄 License

MIT © 2026 ArborFlow Contributors
