---
name: harness-doctor
description: Read-only audit of an agent harness — MCP servers, hook timeouts, auto-compaction and dirty-tree output — followed by reversible fixes with a backup. Use when an agent feels slow, forgetful or unreliable.
---

# harness-doctor

A harness rarely fails loudly. It gets slower as MCP servers, hooks and
always-loaded files accumulate, and the model gets blamed for it.

This skill measures that cost, explains it in plain language, and changes
nothing until you have a backup.

## Run the audit

```bash
python3 scripts/audit.py --cwd .
```

Add `--json` for a machine-readable report. The script is read-only: it opens
config files, checks binaries, and runs `git status --porcelain`. It never
prints command strings, environment values or tokens.

What it looks at:

| Area | Check |
|---|---|
| MCP | configured vs enabled (`enabled = false` is respected), missing binaries |
| Hooks | every hook entry that lacks an explicit `timeout` |
| Context | `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE`, Codex `model_auto_compact_token_limit` |
| Git | path count and byte size of the dirty working tree |

## How to respond

1. Run the audit, then read the JSON.
2. Explain at most the three findings with the highest cost. One sentence each:
   what it costs, why it costs that, what changes if it is fixed.
3. Sort the rest into "fix now", "fix when convenient" and "leave alone".
   Do not turn the report into a checklist of everything that is technically
   true.
4. Before touching a file, create a timestamped copy:

   ```bash
   cp -p ~/.claude/settings.json ~/.claude/settings.json.bak.$(date +%Y%m%d-%H%M%S)
   ```

   Write a `restore.sh` next to the backups that copies every file back.
5. Apply one reversible fix at a time, with the user's confirmation:
   - disabling an MCP server that has not been used in weeks;
   - adding an explicit `timeout` to a hook;
   - lowering the auto-compact threshold;
   - replacing a hook that dumps `git status` with a one-line count.

   Never remove a hook wholesale, never rewrite a config from scratch, and
   never touch credentials.
6. Re-run `python3 scripts/audit.py --cwd .` and show the before/after numbers.
7. Delete nothing the user did not ask you to delete. If a fix cannot be
   undone with `restore.sh`, do not apply it.

## Rules

- Read-only first. No edits during the audit.
- Never echo secrets. The audit already avoids them; do not add raw config
  dumps to the conversation.
- One variable at a time. Two fixes in one step make the result unattributable.
- If the report is clean, say so and stop.
