---
name: agentspace-advisor
description: >-
  Use Gemini 4 Neon (gemini-4-neon) or Gemini 4 Carbon (gemini-4-carbon) in IOH
  Agentspace as an external Senior Architect / Advisor when Antigravity is running
  a lighter local model (e.g., Hydrogen). Shares local codebase context efficiently
  via `-f <file_path>` without burning Antigravity output tokens, and writes an
  actionable implementation plan to disk via `-o advisor_plan.md --summary-only`.
---

# Agentspace Advisor Mode (Hydrogen Executor + Neon/Carbon Architect)

## Model Selection: `gemini-4-neon` (HIGH) vs. `gemini-4-carbon` (HIGH)

- **Default — `gemini-4-neon` + `HIGH` thinking:** Use for almost all advisory tasks (architecture, refactoring, root-cause debugging, science/math/workflow logic). It outperforms `gemini-4-carbon` (`MEDIUM`), is ~2× faster than Carbon, and Agentspace's `ThinkingLevel` caps at `HIGH` (`XHIGH` is rejected with `HTTP 400`).
- **Override — `gemini-4-carbon` + `HIGH` thinking:** Explicitly pass `--model gemini-4-carbon --thinking HIGH` (or `model="gemini-4-carbon", thinking_level="HIGH"`) **only** when the task involves sprawling, ultra-long-context (`256k–1M` tokens) codebase navigation or long-horizon multi-step agentic audits where Carbon's persistence edges out Neon.
  - **Private Cache Rule:** Neon and Carbon do NOT share implicit caches. When escalating from Neon to Carbon, start a fresh `session_tag` (e.g., `<8_char_conv_id>-carbon`) rather than switching models mid-session.

## When to Use vs. When NOT to Use

- **USE `agentspace-advisor` when:**
  - Antigravity is running a lighter local model (e.g., Hydrogen) and needs deep architectural reasoning, multi-file refactoring plans, or complex root-cause debugging.
  - You want **Gemini 4 Neon (`gemini-4-neon`)** or **Gemini 4 Carbon (`gemini-4-carbon`)** with `--thinking HIGH` to review local files and produce a step-by-step implementation manifest.
- **DO NOT USE `agentspace-advisor` when:**
  - Performing trivial local edits, simple syntax/lint fixes, or routine unit-test loops. Keep those **100% local in Antigravity**.

---

## Core Workflow (Advisor as Planner, Small Model as Executor)

1. **Mandatory `cwd` & Static Prefix Guard + Attach Local Files (`files` / `-f`):**
   - **ALWAYS** pass the explicit repository root to `cwd` (**NEVER** `/` or `$HOME`, which injects OS/app trees and pollutes the `>= 4,096`-token implicit cache prefix).
   - Never paste large file contents into the prompt. Pass files, directories (e.g. `src/`), or globs (e.g. `src/**/*.py`) directly so they are read from disk.
2. **Use `agentspace_advise` (MCP) or `--advise` (CLI):**
   - Automatically selects `gemini-4-neon` + `HIGH` thinking (override with `--model gemini-4-carbon --thinking HIGH` / `model="gemini-4-carbon", thinking_level="HIGH"` for `256k–1M` long-context audits), attaches a compact repo file tree (`include_tree=True` / `--tree`), injects the **Planner Implementation Manifest** framing, and saves to `advisor_plan.md` with `--summary-only`.
3. **Maintain Session Continuity (`session_tag`):**
   - Attach core stable files once in Turn 1; on follow-up turns reuse `session_tag` (`<8_char_conv_id>`) and attach ONLY newly requested delta files (`REPO FILE TREE UNCHANGED IN SESSION` preserves prefix caching).
4. **Mandatory `[NEED_CONTEXT]` Follow-Up Gate (NEVER Ignore):**
   - If the Advisor responds with `[NEED_CONTEXT]` (or `[NEED CONTEXT]`), **STOP — do NOT guess or start editing**. Gather every requested file/command output locally and call `agentspace_advise` / `--advise` again with the **same `session_tag`** (cap at 2–3 rounds) until the Advisor returns a final `<antigravity_spec>` without `[NEED_CONTEXT]`.
5. **Execute Locally:**
   - Read the saved `advisor_plan.md` locally and apply the edits + run the verification commands in Antigravity. When executing `advisor_plan.md` locally on Hydrogen, default to `MEDIUM` thinking/effort for deterministic line-level specs and step up to `HIGH` only on test failures or repair loops.

### Option A: Zero-Friction MCP (`agentspace_advise`)

```python
agentspace_advise(
    task="Refactor auth middleware to support token rotation and add unit tests.",
    files=["src/auth/", "tests/test_auth.py"],
    cwd="/path/to/repo",
    session_tag="<8_char_conv_id>",
)
```

### Option B: CLI (`--advise`)

```bash
python3 "$HOME/Documents/Projects/agentspace-bridge/agentspace_cli.py" "Refactor auth middleware to support token rotation." --advise -f src/auth/ -f tests/test_auth.py --session-tag <8_char_conv_id>
```

*(Note: If `agentspace_cli.py` backgrounds after `WaitMsBeforeAsync`, do **not** poll `manage_task` or set `schedule` timers—end your turn and wait for Antigravity's reactive wakeup.)*
