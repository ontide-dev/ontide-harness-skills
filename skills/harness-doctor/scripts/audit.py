#!/usr/bin/env python3
"""Read-only audit of a coding-agent harness.

Checks MCP servers, hook timeouts, auto-compaction settings and the cost of a
dirty git working tree. Prints counts and names only: no command strings, no
environment values, no tokens. Safe to run on any machine.

Usage:
    python3 audit.py [--cwd DIR] [--json]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

VERSION = "0.1.0"
DIRTY_TREE_PATHS = 200
DIRTY_TREE_BYTES = 20000
COMPACT_WARN_PCT = 75


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def home_dir(override: str | None) -> Path:
    return Path(override).expanduser().resolve() if override else Path.home()


def display(path: Path, home: Path, cwd: Path) -> str:
    """Render a path with ~ and . instead of absolute user paths."""
    try:
        rel_cwd = path.expanduser().resolve().relative_to(cwd)
        return "." if str(rel_cwd) == "." else "./" + rel_cwd.as_posix()
    except (ValueError, OSError):
        pass
    try:
        rel_home = path.expanduser().resolve().relative_to(home)
        return "~" if str(rel_home) == "." else "~/" + rel_home.as_posix()
    except (ValueError, OSError):
        return path.name


def read_json(path: Path) -> dict | None:
    try:
        with path.open("r", encoding="utf-8") as handle:
            value = json.load(handle)
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


class Report:
    def __init__(self) -> None:
        self.findings: list[dict] = []

    def add(self, level: str, code: str, title: str, detail: str = "") -> None:
        self.findings.append({"level": level, "code": code, "title": title, "detail": detail})

    def count(self, level: str) -> int:
        return sum(1 for finding in self.findings if finding["level"] == level)

    def extend(self, findings: list[dict]) -> None:
        self.findings.extend(findings)


# --------------------------------------------------------------------------
# MCP discovery
# --------------------------------------------------------------------------


def normalise_mcp(name: str, source: str, entry: dict) -> dict:
    enabled = entry.get("enabled", True)
    if entry.get("disabled") is True:
        enabled = False
    command = entry.get("command")
    if isinstance(command, list):
        command = command[0] if command else ""
    transport = "remote" if entry.get("url") else "stdio"
    return {
        "name": name,
        "source": source,
        "enabled": bool(enabled),
        "transport": transport,
        "command": command if isinstance(command, str) else "",
    }


def collect_claude(home: Path, cwd: Path) -> list[dict]:
    servers: list[dict] = []
    candidates = [
        home / ".claude" / "settings.json",
        cwd / ".claude" / "settings.json",
        cwd / ".claude" / "settings.local.json",
        cwd / ".mcp.json",
    ]
    for path in candidates:
        data = read_json(path)
        if not data:
            continue
        block = data.get("mcpServers")
        if not isinstance(block, dict):
            continue
        label = display(path, home, cwd)
        for name, entry in block.items():
            if isinstance(entry, dict):
                servers.append(normalise_mcp(name, label, entry))
    return servers


def parse_codex_mcp(text: str) -> list[dict]:
    servers: dict[str, dict] = {}
    current: str | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        header = re.match(r'^\[mcp_servers\.(?:"([^"]+)"|([A-Za-z0-9_.-]+))\]$', line)
        if header:
            name = header.group(1) or header.group(2)
            # `[mcp_servers.foo.env]` is a nested table, not a server of its own.
            if re.search(r"\.(env|http_headers|headers)$", name):
                current = None
                continue
            current = name
            servers.setdefault(current, {})
            continue
        if line.startswith("["):
            current = None
            continue
        if current is None:
            continue
        pair = re.match(r"^([A-Za-z0-9_]+)\s*=\s*(.+)$", line)
        if not pair:
            continue
        key, value = pair.group(1), unquote(pair.group(2))
        if key == "enabled":
            servers[current]["enabled"] = value.lower() != "false"
        elif key == "command":
            servers[current]["command"] = value
        elif key == "url":
            servers[current]["url"] = value
    return [normalise_mcp(name, "~/.codex/config.toml", entry) for name, entry in servers.items()]


def collect_codex(home: Path, cwd: Path) -> list[dict]:
    text = read_text(home / ".codex" / "config.toml")
    if not text:
        return []
    return parse_codex_mcp(text)


def collect_opencode(home: Path, cwd: Path) -> list[dict]:
    servers: list[dict] = []
    for path in [home / ".config" / "opencode" / "opencode.json", cwd / "opencode.json"]:
        data = read_json(path)
        if not data:
            continue
        block = data.get("mcp")
        if not isinstance(block, dict):
            continue
        label = display(path, home, cwd)
        for name, entry in block.items():
            if isinstance(entry, dict):
                servers.append(normalise_mcp(name, label, entry))
    return servers


def collect_gemini(home: Path, cwd: Path) -> list[dict]:
    servers: list[dict] = []
    candidates = [
        home / ".gemini" / "settings.json",
        home / ".gemini" / "antigravity-cli" / "settings.json",
        cwd / ".gemini" / "settings.json",
    ]
    for path in candidates:
        data = read_json(path)
        if not data:
            continue
        block = data.get("mcpServers")
        if not isinstance(block, dict):
            continue
        label = display(path, home, cwd)
        for name, entry in block.items():
            if isinstance(entry, dict):
                servers.append(normalise_mcp(name, label, entry))
    return servers


def binary_exists(command: str, home: Path) -> bool:
    if not command:
        return False
    expanded = os.path.expanduser(command)
    if os.path.sep in expanded or expanded.startswith("."):
        return os.path.isfile(expanded) and os.access(expanded, os.X_OK)
    return shutil.which(command) is not None


def audit_mcp(servers: list[dict], home: Path, report: Report) -> dict:
    enabled = [server for server in servers if server["enabled"]]
    disabled = [server for server in servers if not server["enabled"]]
    broken = []
    for server in enabled:
        if server["transport"] == "remote":
            continue
        if not binary_exists(server["command"], home):
            broken.append(server)
            report.add(
                "warn",
                "mcp-broken-command",
                'MCP "%s" cannot start: command not found' % server["name"],
                "source: %s" % server["source"],
            )
    if disabled:
        report.add(
            "info",
            "mcp-disabled",
            "%d MCP server(s) already disabled" % len(disabled),
            ", ".join(server["name"] for server in disabled[:8]),
        )
    if len(enabled) >= 12:
        report.add(
            "warn",
            "mcp-many",
            "%d MCP servers enabled" % len(enabled),
            "each one keeps its tool schema in context on every turn",
        )
    if not servers:
        report.add("info", "mcp-none", "No MCP servers configured")
    return {
        "configured": len(servers),
        "enabled": len(enabled),
        "disabled": len(disabled),
        "broken": [server["name"] for server in broken],
        "servers": [
            {
                "name": server["name"],
                "source": server["source"],
                "enabled": server["enabled"],
                "transport": server["transport"],
            }
            for server in servers
        ],
    }


# --------------------------------------------------------------------------
# Hooks
# --------------------------------------------------------------------------


def flatten_hooks(event: str, node) -> list[tuple[str, dict]]:
    found: list[tuple[str, dict]] = []
    if isinstance(node, list):
        for item in node:
            found.extend(flatten_hooks(event, item))
    elif isinstance(node, dict):
        if isinstance(node.get("command"), str):
            found.append((event, node))
        else:
            for key in ("hooks", "items", "entries"):
                if key in node:
                    found.extend(flatten_hooks(event, node[key]))
    return found


def collect_hooks(config: dict, source: str) -> list[dict]:
    hooks = config.get("hooks")
    if hooks is None:
        return []
    entries: list[tuple[str, dict]] = []
    if isinstance(hooks, dict):
        for event, node in hooks.items():
            entries.extend(flatten_hooks(event, node))
    else:
        entries.extend(flatten_hooks("hooks", hooks))
    return [
        {
            "event": event,
            "source": source,
            "has_timeout": isinstance(entry.get("timeout"), (int, float)),
            "timeout": entry.get("timeout") if isinstance(entry.get("timeout"), (int, float)) else None,
        }
        for event, entry in entries
    ]


def collect_all_hooks(home: Path, cwd: Path) -> list[dict]:
    hooks: list[dict] = []
    candidates = [
        home / ".claude" / "settings.json",
        cwd / ".claude" / "settings.json",
        cwd / ".claude" / "settings.local.json",
        home / ".codex" / "hooks.json",
        home / ".gemini" / "settings.json",
        home / ".gemini" / "antigravity-cli" / "hooks.json",
    ]
    for path in candidates:
        data = read_json(path)
        if not data:
            continue
        hooks.extend(collect_hooks(data, display(path, home, cwd)))
    return hooks


def audit_hooks(hooks: list[dict], report: Report) -> dict:
    missing = [hook for hook in hooks if not hook["has_timeout"]]
    by_event: dict[str, int] = {}
    for hook in hooks:
        by_event[hook["event"]] = by_event.get(hook["event"], 0) + 1
    for hook in missing:
        report.add(
            "warn",
            "hook-missing-timeout",
            "Hook on %s has no explicit timeout" % hook["event"],
            "a stuck command blocks the whole turn; source: %s" % hook["source"],
        )
    if hooks and not missing:
        report.add("ok", "hook-timeouts", "All %d hook entries declare a timeout" % len(hooks))
    if not hooks:
        report.add("info", "hook-none", "No hooks configured")
    return {
        "total": len(hooks),
        "missing_timeout": len(missing),
        "by_event": by_event,
    }


# --------------------------------------------------------------------------
# Context / compaction / git
# --------------------------------------------------------------------------


def parse_codex_compact_limit(text: str) -> int | None:
    match = re.search(r"^\s*model_auto_compact_token_limit\s*=\s*(\d+)", text, re.MULTILINE)
    return int(match.group(1)) if match else None


def audit_context(home: Path, cwd: Path, report: Report) -> dict:
    settings = read_json(home / ".claude" / "settings.json") or {}
    env_block = settings.get("env") if isinstance(settings.get("env"), dict) else {}
    raw_override = env_block.get("CLAUDE_AUTOCOMPACT_PCT_OVERRIDE")
    override = None
    if isinstance(raw_override, (int, float)):
        override = float(raw_override)
    elif isinstance(raw_override, str) and raw_override.strip().isdigit():
        override = float(raw_override.strip())

    codex_text = read_text(home / ".codex" / "config.toml") or ""
    codex_limit = parse_codex_compact_limit(codex_text)

    if override is None:
        report.add(
            "info",
            "compact-unset",
            "No explicit auto-compact threshold",
            "Claude Code compacts late by default; an explicit value such as 55 keeps turns lighter",
        )
    elif override > COMPACT_WARN_PCT:
        report.add(
            "warn",
            "compact-late",
            "Auto-compact threshold is %.0f%%" % override,
            "compacting this late leaves little room before a truncated turn",
        )
    else:
        report.add("ok", "compact-early", "Auto-compact threshold is %.0f%%" % override)

    if codex_text and codex_limit is None:
        report.add(
            "info",
            "codex-compact-unset",
            "Codex config has no model_auto_compact_token_limit",
        )
    return {
        "claude_autocompact_pct": override,
        "codex_compact_token_limit": codex_limit,
    }


def audit_git(cwd: Path, report: Report) -> dict:
    try:
        result = subprocess.run(
            ["git", "-C", str(cwd), "status", "--porcelain"],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        report.add("info", "git-unavailable", "Not a git working tree (skipped)")
        return {"tracked": False, "paths": 0, "bytes": 0}
    if result.returncode != 0:
        report.add("info", "git-unavailable", "Not a git working tree (skipped)")
        return {"tracked": False, "paths": 0, "bytes": 0}
    output = result.stdout
    paths = len([line for line in output.splitlines() if line.strip()])
    size = len(output.encode("utf-8"))
    if paths >= DIRTY_TREE_PATHS or size >= DIRTY_TREE_BYTES:
        report.add(
            "warn",
            "git-dirty-tree",
            "Working tree is large: %d paths, %.1f KB" % (paths, size / 1024),
            "hooks that pipe `git status` into context pay this on every turn",
        )
    else:
        report.add("ok", "git-clean-enough", "Working tree: %d paths, %.1f KB" % (paths, size / 1024))
    return {"tracked": True, "paths": paths, "bytes": size}


# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------


def render_text(payload: dict) -> str:
    lines: list[str] = []
    mcp = payload["mcp"]
    hooks = payload["hooks"]
    context = payload["context"]
    git = payload["git"]
    summary = payload["summary"]
    lines.append("Harness health — %s" % payload["cwd"])
    lines.append("=" * 64)
    lines.append(
        "Summary: %d ok · %d warn · %d info"
        % (summary["ok"], summary["warn"], summary["info"])
    )
    lines.append("")
    lines.append(
        "MCP servers: %d configured · %d enabled · %d disabled"
        % (mcp["configured"], mcp["enabled"], mcp["disabled"])
    )
    if mcp["broken"]:
        lines.append("  broken commands: %s" % ", ".join(mcp["broken"]))
    lines.append("")
    lines.append("Hooks: %d entries · %d without timeout" % (hooks["total"], hooks["missing_timeout"]))
    if hooks["by_event"]:
        events = ", ".join("%s=%d" % item for item in sorted(hooks["by_event"].items()))
        lines.append("  events: %s" % events)
    lines.append("")
    threshold = context["claude_autocompact_pct"]
    lines.append(
        "Auto-compact: %s"
        % ("unset" if threshold is None else "%.0f%%" % threshold)
    )
    if context["codex_compact_token_limit"] is not None:
        lines.append("Codex compact limit: %d tokens" % context["codex_compact_token_limit"])
    lines.append("")
    if git["tracked"]:
        lines.append("Working tree: %d paths · %.1f KB" % (git["paths"], git["bytes"] / 1024))
    else:
        lines.append("Working tree: not a git repository")
    lines.append("")
    lines.append("Findings")
    lines.append("-" * 64)
    for finding in payload["findings"]:
        lines.append("[%s] %s" % (finding["level"].upper(), finding["title"]))
        if finding["detail"]:
            lines.append("       %s" % finding["detail"])
    lines.append("")
    lines.append("Read-only audit. Nothing was modified.")
    return "\n".join(lines)


def build_payload(home: Path, cwd: Path) -> dict:
    report = Report()
    servers = (
        collect_claude(home, cwd)
        + collect_codex(home, cwd)
        + collect_opencode(home, cwd)
        + collect_gemini(home, cwd)
    )
    mcp = audit_mcp(servers, home, report)
    hooks = audit_hooks(collect_all_hooks(home, cwd), report)
    context = audit_context(home, cwd, report)
    git = audit_git(cwd, report)
    return {
        "version": VERSION,
        "generated_at": now_iso(),
        "cwd": str(cwd),
        "mcp": mcp,
        "hooks": hooks,
        "context": context,
        "git": git,
        "findings": report.findings,
        "summary": {
            "ok": report.count("ok"),
            "warn": report.count("warn"),
            "info": report.count("info"),
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read-only audit of a coding-agent harness (MCP, hooks, context, git)."
    )
    parser.add_argument("--cwd", default=os.getcwd(), help="project directory to inspect")
    parser.add_argument("--home", default=None, help="override the home directory (testing)")
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    args = parser.parse_args(argv)

    cwd = Path(args.cwd).expanduser().resolve()
    if not cwd.is_dir():
        parser.error("--cwd is not a directory: %s" % args.cwd)
    home = home_dir(args.home)

    payload = build_payload(home, cwd)
    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(render_text(payload))
    return 0


if __name__ == "__main__":
    sys.exit(main())
