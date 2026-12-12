# ontide-harness-skills

Two read-only audits for coding-agent setups. They answer one question: what is
this harness spending on every turn before it does any work?

| Skill | Question | Output |
|---|---|---|
| **harness-doctor** | Which MCP servers, hooks and context settings are quietly costing time and tokens? | MCP inventory, hooks without `timeout`, auto-compact threshold, dirty-tree size |
| **skill-diet** | How much do installed skills add to every prompt? | L1 bytes and tokens per turn, shared symlinks vs duplicate copies, bloated descriptions and entry docs |

Both scripts are pure Python 3 standard library. No dependencies, no network
calls, no writes.

## Run it

```bash
git clone https://github.com/ontide-dev/ontide-harness-skills.git
cd ontide-harness-skills

python3 skills/harness-doctor/scripts/audit.py --cwd /path/to/project
python3 skills/skill-diet/scripts/skill_diet.py --cwd /path/to/project
```

Add `--json` when an agent should read the result instead of a human.

## Install as agent skills

Copy the folder into the skill root your agent reads. Nothing else is required.

| Agent | Skill root | Install |
|---|---|---|
| Claude Code | `~/.claude/skills` | `cp -R skills/harness-doctor skills/skill-diet ~/.claude/skills/` |
| Codex | `~/.codex/skills` | `cp -R skills/harness-doctor skills/skill-diet ~/.codex/skills/` |
| OpenCode | `~/.config/opencode/skills` | `cp -R skills/harness-doctor skills/skill-diet ~/.config/opencode/skills/` |
| Gemini CLI | `~/.gemini/config/skills` | `cp -R skills/harness-doctor skills/skill-diet ~/.gemini/config/skills/` |

Then ask the agent to run the audit. Each `SKILL.md` tells it how to read the
report, take a backup, apply reversible fixes and verify the result.

## What the numbers look like

Measured on a real 40k-line monorepo before and after a harness cleanup. The
absolute values depend on your machine; the shape of the problem does not.

| Signal | Before | After |
|---|---:|---:|
| MCP cold start | 30s+ | 0.12s |
| Dirty-tree hook output per turn | 55 KB | 214 B |
| Prompt load | 2.75s | 0.44s |

None of these were errors. The agent still answered; it just answered with less
room to think.

## What the audits check

`harness-doctor`

- MCP servers from Claude Code (`settings.json`, `.mcp.json`), Codex
  (`config.toml`), OpenCode (`opencode.json`) and Gemini CLI — including
  `enabled = false` and missing command binaries.
- Every hook entry for a missing explicit `timeout`.
- `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE` and Codex `model_auto_compact_token_limit`.
- Dirty working-tree path count and byte size, the usual source of accidental
  context bloat.

`skill-diet`

- Standard skill roots for Claude Code, Codex, OpenCode, the shared `~/.agents`
  root and Gemini CLI.
- L1 static cost per skill (`name` + `description`), tokens estimated at
  `bytes / 4`.
- Shared symlinks (counted once) versus true duplicate copies (flagged).
- Descriptions over 300 characters and entry docs over 16 KB.

## Design rules

- **Read-only by default.** The audit changes nothing. Fixes are the agent's
  job, one at a time, after a backup.
- **No secrets in output.** Command strings and environment values are never
  printed; only names, counts and paths.
- **Standard library only.** If `python3` exists, the scripts run.
- **Small surface.** Two scripts, two `SKILL.md` files, one test suite.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

Fixtures are synthetic temporary directories, so the tests never read your real
agent configuration.

## License

MIT — see [LICENSE](LICENSE).

---

*Want a visual Harness Health dashboard + mobile remote control for your agent team? Try [Ontide](https://ontide.dev).*
