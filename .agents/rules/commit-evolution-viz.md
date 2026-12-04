---
description: Visualize agent evolution and per-round architecture in monochrome black-and-white evolution.html after every commit (no secondary or eyebrow text).
trigger: always_on
---

# Post-Commit Evolution Visualization Rule

After every `git commit` in this repository, you MUST update `/Users/rashad/agent-trial/evolution.html` to reflect the latest commit history and show how the AgentOps Course Agent and its architecture are evolving.

## Requirements

1. **Always Include All Commits (Every Round)**:
   - Keep all previous commits in chronological order and append the new commit with accurate `git log --stat` metrics (hash, timestamp, commit message, files changed, insertions, deletions, test count, and capability changes).
   - Include an inline SVG **Architecture Diagram** for **every round/commit**, visually depicting the system components, control flow, guardrails, and UI structure at that commit.
2. **Strict Monochrome White & Black Only**:
   - Use ONLY pure white (`#ffffff`), pure black (`#000000`), and neutral monochrome grays (`#f4f4f4`, `#e5e5e5`, `#d4d4d4`) for subtle structural contrast.
   - Do NOT use green or any other chromatic color anywhere in the document.
3. **Strict Typography Rule — No Secondary or Eyebrow Text**:
   - Do NOT include eyebrow text (small uppercase kicker labels above headings or cards).
   - Do NOT include secondary/subtitle paragraphs or helper taglines beneath titles or section headers.
   - Use direct primary headings, concise data labels, numbers, architecture diagrams, charts, and capability chips only.
4. **Self-Contained Output**:
   - Single standalone HTML file with zero external CDN dependencies.
