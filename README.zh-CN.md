# ontide-harness-skills

两个只读的体检脚本，只回答一个问题：这一轮对话开始之前，你的 Agent 环境已经花掉了多少时间和上下文？

| Skill | 回答什么 | 输出 |
|---|---|---|
| **harness-doctor** | 哪些 MCP、Hook 和上下文设置正在悄悄拖慢 Agent？ | MCP 清单、缺 `timeout` 的 Hook、自动压缩阈值、脏工作树体积 |
| **skill-diet** | 装了一堆 Skill，每轮到底占多少 token？ | 每轮 L1 字节与 token、共享软链 vs 重复副本、过胖的描述和入口文档 |

两个脚本都是纯 Python 3 标准库，零依赖、不联网、默认不写任何文件。

## 直接运行

```bash
git clone https://github.com/ontide-dev/ontide-harness-skills.git
cd ontide-harness-skills

python3 skills/harness-doctor/scripts/audit.py --cwd /你的/项目
python3 skills/skill-diet/scripts/skill_diet.py --cwd /你的/项目
```

交给 Agent 读时加 `--json`。

## 装成 Agent Skill

把目录复制到对应 Agent 的 skill 根目录即可，不需要其它配置。

| Agent | Skill 根目录 | 安装 |
|---|---|---|
| Claude Code | `~/.claude/skills` | `cp -R skills/harness-doctor skills/skill-diet ~/.claude/skills/` |
| Codex | `~/.codex/skills` | `cp -R skills/harness-doctor skills/skill-diet ~/.codex/skills/` |
| OpenCode | `~/.config/opencode/skills` | `cp -R skills/harness-doctor skills/skill-diet ~/.config/opencode/skills/` |
| Gemini CLI | `~/.gemini/config/skills` | `cp -R skills/harness-doctor skills/skill-diet ~/.gemini/config/skills/` |

装好后让 Agent 跑一次审计。每个 `SKILL.md` 都写了流程：读报告 → 用大白话解释 → 先备份并生成 `restore.sh` → 只做可回滚的改动 → 复跑验证。

## 实测数字

真实 4 万行 monorepo，清理前后对比。绝对值取决于机器，问题的形状不取决于机器。

| 指标 | 之前 | 之后 |
|---|---:|---:|
| MCP 冷启动 | 30 秒以上 | 0.12 秒 |
| 脏树 Hook 每轮注入 | 55 KB | 214 B |
| 提示词加载 | 2.75 秒 | 0.44 秒 |

这三项都不报错。Agent 照样回答，只是可用的思考空间变小了。

## 审计范围

`harness-doctor`

- Claude Code（`settings.json`、`.mcp.json`）、Codex（`config.toml`）、
  OpenCode（`opencode.json`）、Gemini CLI 里配置的 MCP，会识别
  `enabled = false` 和缺失的命令。
- 每一个没写显式 `timeout` 的 Hook。
- `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE` 与 Codex 的
  `model_auto_compact_token_limit`。
- 脏工作树的文件数与字节数——上下文被悄悄撑大的常见来源。

`skill-diet`

- Claude Code、Codex、OpenCode、共享 `~/.agents`、Gemini CLI 的标准 skill 目录。
- 每个 Skill 的 L1 静态成本（`name` + `description`），token 按 `字节数 / 4` 估算。
- 共享软链只算一次，真正的重复副本单独标出。
- 描述超过 300 字符、入口文档超过 16 KB 都会提示。

## 设计原则

- **默认只读。** 审计不改任何文件；修什么、怎么修由 Agent 按流程来。
- **不输出机密。** 只打印名字、计数和路径，绝不打印命令原文或环境变量值。
- **只用标准库。** 有 `python3` 就能跑。
- **小体积。** 两个脚本、两个 `SKILL.md`、一套测试。

## 测试

```bash
python3 -m unittest discover -s tests -v
```

测试全部使用临时目录合成数据，不会读你本机的真实配置。

## 许可

MIT，见 [LICENSE](LICENSE)。

---

*想要可视化的 Harness Health 面板 + 手机远程管理你的 Agent 团队？可以试试 [Ontide](https://ontide.dev)。*
