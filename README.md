# AgentOps Course Agent

A sandboxed, observable coding agent with a green matrix-themed Textual TUI, powered by LiteLLM (supports OpenAI, Anthropic, Gemini, Ollama, OpenRouter, etc.).

## Features

- **Workspace Sandboxing**: Strictly confines all file reads, writes, edits, searches, and command execution to the configured workspace directory (blocks path traversal & symlink escapes).
- **Command Line + Guardrails**: Runs shell commands inside the workspace with dangerous-command blocking, path-escape checks, timeout enforcement, environment scrubbing, and output truncation.
- **Coding & Inspection Tools**: `read_file`, `write_file`, `edit_file`, `list_files`, `search_code`, `run_command`, `verify_code`, `remember`, `recall_memory`.
- **Code Verification**: Syntax validation, linting/testing, and script execution directly via `verify_code` and `run_command`.
- **Memory, Context Management & Checkpointing**:
  - In-session conversation history with token-budgeted compaction.
  - Persistent SQLite cross-session memory (`remember` / `recall_memory`) and resumable sessions.
  - Checkpointing that saves both conversation state and workspace file snapshots so you can roll back cleanly.
- **Usage Stats & Observability**: Live token counts (prompt / completion / total), estimated cost, elapsed time, and a dedicated steps & tool-calls inspector in the TUI.
- **Green Textual TUI**: Features the **AgentOps Course Agent** ASCII art header, interactive chat, live tool-call trace panel, and slash commands.

## Quick Start

```bash
# Activate the virtual environment
source .venv/bin/activate

# Configure your API key & model
cp .env.example .env
# Edit .env and set e.g. OPENAI_API_KEY=... and AGENTOPS_MODEL=openai/gpt-4o-mini

# Launch the TUI pointed at a workspace
agentops-agent --workspace /path/to/your/project --model openai/gpt-4o-mini
```

## TUI Slash Commands

- `/help` — Show available commands
- `/checkpoint [label]` — Save a conversation + workspace snapshot
- `/checkpoints` — List saved checkpoints
- `/restore <id>` — Restore conversation & workspace to a checkpoint
- `/sessions` — List saved sessions
- `/load <session_id>` — Load a previous session
- `/memory` — Show persistent cross-session memories
- `/compact` — Compact conversation context to save tokens
- `/model <name>` — Switch LiteLLM model at runtime
- `/clear` — Start a fresh session
- `/quit` — Exit the TUI
