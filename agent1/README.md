# Sudoku Master 🧩

A modern, responsive, feature-rich Sudoku game built with vanilla HTML5, CSS3, and JavaScript.

## Features

- **Algorithmic Puzzle Generator**: 4 difficulty levels (*Easy*, *Medium*, *Hard*, *Expert*) generating valid boards with guaranteed unique solutions.
- **Full Gameplay Controls**:
  - Cell selection via mouse, touch, or arrow keys (`↑`, `↓`, `←`, `→`).
  - Digit input via keyboard numbers `1`–`9` or on-screen number pad.
  - Pencil notes mode (hotkey `N`) for candidate tracking.
  - Undo / Redo history with multi-level stack (hotkeys `Ctrl+Z` / `Ctrl+Y`).
  - Erase / Delete (hotkeys `Backspace`, `Delete`).
  - Smart Hint system showing valid candidates or placing correct values.
  - Conflict highlighting and error counter (3 strikes mode or casual mode).
  - Digit remaining counter showing completed numbers (1–9).
- **Themes & Customization**:
  - Light mode, Dark mode, and Sepia mode.
  - Auto-saved game state in `localStorage` with resume option.
  - High score and best time tracking per difficulty.
- **Audio & Animations**:
  - Synthesized sound effects using the Web Audio API (no external files needed).
  - Confetti particle celebration upon winning.
  - Toggle sound mute (hotkey `M`).
- **Zero External Dependencies**: Pure client-side web application.

---

## How to Run Locally

You can launch the game locally using Python's built-in server script:

```bash
# Option 1: Using the provided launcher script (auto-opens browser)
python3 serve.py

# Option 2: Specify a custom port
python3 serve.py 8080

# Option 3: Standard Python HTTP module
python3 -m http.server 8000
```

Then visit:
```
http://localhost:8000
```
or open `index.html` directly in any modern web browser!

---

## Keyboard Shortcuts

| Key | Action |
|---|---|
| `1` – `9` | Enter digit or note |
| `Backspace` / `Delete` | Erase cell |
| `Arrow Keys` (`↑ ↓ ← →`) | Navigate grid |
| `N` | Toggle Pencil Notes mode |
| `H` | Request Hint |
| `U` or `Ctrl+Z` | Undo |
| `Ctrl+Y` / `Ctrl+Shift+Z` | Redo |
| `Space` or `P` | Pause / Resume timer |
| `M` | Toggle sound on/off |
| `Escape` | Close modals / clear selection |

---

## Running Tests

To run the automated Sudoku engine tests:

```bash
node tests/test_sudoku.js
```
