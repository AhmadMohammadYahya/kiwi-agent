# Kiwi

A sandboxed, extensible AI agent harness with a Textual TUI, pluggable agent profiles (`coding`, `research`, `core`, and custom `module:ATTR` profiles), powered by LiteLLM (supports OpenAI, Anthropic, Gemini, Ollama, OpenRouter, etc.).

## Features

- **Reusable Core & Pluggable Profiles**: Built on a domain-agnostic `CoreAgent` + `AgentProfile` / `ToolSpec` framework (`coding`, `research`, `core`, plus custom profiles via `--profile module.path:ATTR` or `/profile`).
- **Workspace & Alpine Docker Sandboxing**: Strict path/symlink confinement to the workspace directory, plus optional full container isolation using hardened Alpine Linux Docker images (`--docker`, `--docker-image alpine:3.20`).
- **3-Tier Guardrails + Safety Classifier + Human-in-the-Loop**:
  - Deterministic allow / ask-human (`ApprovalModal`) / hard-block tiers (with `curl` allowed).
  - Two-stage `SafetyClassifier` (fast heuristics + LLM classification model) guarding prompts and commands.
- **Extensibility (`AGENTS.md`, Skills & MCP)**:
  - Auto-loads workspace `AGENTS.md` / `GEMINI.md` instructions.
  - Install and load Skills (`kiwi skill install`, `load_skill`).
  - Install and invoke MCP stdio servers (`kiwi mcp add`, `mcp_call`).
- **Plan Mode & Subagents**: Read-only `/plan` + `/execute` workflow and isolated subagent delegation (`delegate_subagent` / `/subagent`).
- **Web Search, Browser Use & Computer Use**: Internet search via Gemini Google Search grounding through LiteLLM (`web_search`), headless Playwright / HTTP browser automation (`browser_use`), and HITL-approved desktop actions (`computer_use`).
- **Memory, Middle-Out Compaction & Recovery Checkpointing**:
  - SQLite cross-session memory, resumable sessions (`--resume`, `/resume`, `/continue`), and event-driven recovery checkpoints (turn start, mutations, cancellations, network errors) with transient LLM retry backoff.
  - Middle-out two-pass compaction that preserves the system prompt, oldest 10 messages, newest 10 messages, and verbatim extracted knowledge before summarizing only the middle narrative.
- **Cross-Session Audit Log Web UI**: Searchable audit log across all sessions with interactive SVG charts for `p50`/`p90`/`p95`/`p99` latency, event categorization, and requests over time (`kiwi audit` or `/audit`).
- **Textual TUI**: Single-window Markdown stream with inline live step spinner, per-step elapsed timing, slash command autocomplete, and live token/cost/time stats.

## Quick Start

```bash
# Activate the virtual environment
source .venv/bin/activate

# Configure your API key & model
cp .env.example .env
# Edit .env and set e.g. OPENAI_API_KEY / GEMINI_API_KEY / ANTHROPIC_API_KEY

# Launch Kiwi (coding profile)
kiwi --workspace /path/to/your/project --model openai/gpt-4o-mini

# Launch Kiwi Research profile
kiwi --profile research --workspace /path/to/notes

# Launch with Alpine Linux Docker sandboxing
kiwi --docker --workspace /path/to/your/project

# Resume your latest session
kiwi --resume

# Launch the Cross-Session Audit Log Web UI
kiwi audit --port 8765
```

## CLI Subcommands

- `kiwi profiles` — List registered agent profiles
- `kiwi mcp [list | add <name> <cmd> [args...] | remove <name>]` — Manage MCP stdio servers
- `kiwi skill [list | install <name> <path-or-text> | remove <name>]` — Manage Skills
- `kiwi audit [--port 8765]` — Start the Audit Log & Analytics Web UI

## TUI Slash Commands

- `/help` — Show available commands
- `/profile [name|mod:attr]` — List or switch agent profiles live
- `/plan [on|off|task]` — Toggle read-only Plan Mode or plan a task
- `/execute` — Exit Plan Mode and execute the plan
- `/subagent [role |] <prompt>` — Call an isolated subagent
- `/mcp <list|add|remove>` — Manage installed MCP servers
- `/skill <list|install|remove>` — Manage installed Skills
- `/audit [port]` — Launch the Audit Log Web UI in the background
- `/docker [on|off|image]` — Toggle Alpine Linux Docker sandboxing
- `/stop` — Gracefully stop a running turn (`Ctrl+X`)
- `/continue` — Continue an interrupted or errored turn
- `/resume [session_id]` — Resume and replay the latest (or specified) session
- `/sessions` / `/load <session_id>` — List or load saved sessions
- `/max-steps <N|auto>` — Set per-turn step cap or dynamic unlimited steps
- `/checkpoint [label]` / `/checkpoints` / `/restore <id>` — Save, list, or restore checkpoints
- `/memory [query]` — Inspect persistent cross-session memories
- `/compact` — Run two-pass middle-out context compaction
- `/model <name>` — Switch LiteLLM model at runtime
- `/clear` / `/quit` — Start a fresh session or exit Kiwi
