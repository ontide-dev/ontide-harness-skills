---
name: skill-diet
description: Measure the static context cost of installed agent skills. Reads every standard skill root, counts L1 bytes and tokens per turn, separates shared symlinks from duplicate copies, and flags bloated descriptions. Read-only.
---

# skill-diet

Every installed skill adds a name and a description to the prompt before the
model has done anything. Fifty skills is not free; it is a tax paid on every
turn, in every session.

This skill measures the tax and recommends lossless trims.

## Run the audit

```bash
python3 scripts/skill_diet.py --cwd .
```

`--json` prints the structured report. Nothing is modified.

It scans:

- `~/.claude/skills`, `<cwd>/.claude/skills`
- `~/.codex/skills`
- `~/.config/opencode/skills`
- `~/.agents/skills`
- `~/.gemini/config/skills`
- entry docs: `CLAUDE.md`, `AGENTS.md`, `GEMINI.md` (home and project)

For each skill it reports the frontmatter cost (`name` + `description` bytes,
tokens estimated at `bytes / 4`), the full file size, whether the entry is a
symlink, and whether the same content exists in more than one root.

## How to respond

1. Run the audit and read the summary first: total L1 bytes, estimated tokens
   per turn, unique targets, shared symlinks.
2. Separate the three cases before recommending anything:
   - **shared symlink** — one skill, several roots. No action; it is counted
     once.
   - **true duplicate** — two independent copies of the same file. Keep one,
     link or delete the other. Ask before deleting.
   - **unique skill** — judge by the description length and whether the user
     actually invokes it.
3. Recommend in this order:
   - shrink descriptions over 300 characters to one sentence;
   - move reference material out of always-loaded entry docs into files the
     agent reads on demand;
   - retire skills that are installed but never triggered.
4. Never delete a skill directory without confirmation. Prefer moving it to a
   `skills.disabled/` folder so it can be restored.
5. Re-run the audit and show the new L1 total.

## Rules

- The body of a skill loads on demand; the name and description do not. Optimise
  the description first.
- Symlinks are not waste. Duplicates are.
- Entry docs are the most expensive files in the repo. 16 KB of always-loaded
  instructions is a budget, not a target.
- Report numbers, not opinions.
