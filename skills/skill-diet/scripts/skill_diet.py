#!/usr/bin/env python3
"""Read-only audit of the static context cost of installed agent skills.

Scans the standard skill roots for Claude Code, Codex, OpenCode, the shared
~/.agents root and Gemini CLI, then reports how many bytes each agent injects
on every turn (skill name + frontmatter description). Symlinked skills are
counted once; true duplicate copies are reported separately.

Usage:
    python3 skill_diet.py [--cwd DIR] [--json]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

VERSION = "0.1.0"
DESCRIPTION_LIMIT = 300
ENTRY_DOC_LIMIT = 16 * 1024
SKILL_HEAVY_BYTES = 64 * 1024


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def display(path: Path, home: Path, cwd: Path) -> str:
    try:
        rel_cwd = path.expanduser().absolute().relative_to(cwd)
        return "." if str(rel_cwd) == "." else "./" + rel_cwd.as_posix()
    except (ValueError, OSError):
        pass
    try:
        rel_home = path.expanduser().absolute().relative_to(home)
        return "~" if str(rel_home) == "." else "~/" + rel_home.as_posix()
    except (ValueError, OSError):
        return str(path)


def read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def split_frontmatter(text: str) -> tuple[str, str]:
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            rest = text[end + 4 :]
            return text[3:end], rest
    return "", text


def frontmatter_field(block: str, key: str) -> str:
    """Read a scalar YAML field, including folded block scalars."""
    pattern = re.compile(r"^%s:\s*(.*)$" % re.escape(key), re.MULTILINE)
    match = pattern.search(block)
    if not match:
        return ""
    value = match.group(1).strip()
    if value in (">", "|", ">-", "|-", ">+", "|+"):
        lines = block[match.end() :].splitlines()
        collected: list[str] = []
        for line in lines:
            if line.strip() and not line.startswith((" ", "\t")):
                break
            collected.append(line.strip())
        value = " ".join(part for part in collected if part)
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1]
    return re.sub(r"\s+", " ", value).strip()


class Report:
    def __init__(self) -> None:
        self.findings: list[dict] = []

    def add(self, level: str, code: str, title: str, detail: str = "") -> None:
        self.findings.append({"level": level, "code": code, "title": title, "detail": detail})

    def count(self, level: str) -> int:
        return sum(1 for finding in self.findings if finding["level"] == level)


def skill_roots(home: Path, cwd: Path) -> list[tuple[str, Path]]:
    return [
        ("claude-user", home / ".claude" / "skills"),
        ("claude-project", cwd / ".claude" / "skills"),
        ("codex-user", home / ".codex" / "skills"),
        ("opencode-user", home / ".config" / "opencode" / "skills"),
        ("agents-shared", home / ".agents" / "skills"),
        ("gemini-user", home / ".gemini" / "config" / "skills"),
    ]


def entry_docs(home: Path, cwd: Path) -> list[Path]:
    return [
        home / ".claude" / "CLAUDE.md",
        cwd / "CLAUDE.md",
        cwd / ".claude" / "CLAUDE.md",
        home / ".codex" / "AGENTS.md",
        cwd / "AGENTS.md",
        home / ".gemini" / "GEMINI.md",
        cwd / "GEMINI.md",
    ]


def inspect_skill(path: Path, root_id: str, home: Path, cwd: Path, report: Report) -> dict | None:
    skill_file = path / "SKILL.md"
    text = read_text(skill_file)
    if text is None:
        return None
    frontmatter, body = split_frontmatter(text)
    name = frontmatter_field(frontmatter, "name") or path.name
    description = frontmatter_field(frontmatter, "description")
    l1_bytes = len(name.encode("utf-8")) + len(description.encode("utf-8"))
    total_bytes = len(text.encode("utf-8"))
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    try:
        real_path = path.resolve()
    except OSError:
        real_path = path
    entry = {
        "name": name,
        "root": root_id,
        "path": display(path, home, cwd),
        "real_path": display(real_path, home, cwd),
        "linked": path.is_symlink(),
        "description_chars": len(description),
        "l1_bytes": l1_bytes,
        "total_bytes": total_bytes,
        "sha": digest,
    }
    if len(description) > DESCRIPTION_LIMIT:
        report.add(
            "warn",
            "fat-description",
            'Skill "%s" description is %d chars' % (name, len(description)),
            "descriptions are loaded every turn; keep them under %d chars" % DESCRIPTION_LIMIT,
        )
    if total_bytes > SKILL_HEAVY_BYTES:
        report.add(
            "info",
            "heavy-skill",
            'Skill "%s" is %.0f KB on disk' % (name, total_bytes / 1024),
            "body loads on demand, but split large reference docs out of SKILL.md",
        )
    return entry


def build_payload(home: Path, cwd: Path, root_override: str | None = None,
                  entry_override: str | None = None) -> dict:
    report = Report()
    roots: list[dict] = []
    unique: dict[str, dict] = {}
    duplicates: dict[str, list[str]] = {}
    shared: list[dict] = []
    total_l1 = 0

    for root_id, root_path in skill_roots(home, cwd):
        entry = {"id": root_id, "path": display(root_path, home, cwd), "exists": root_path.is_dir(),
                 "skills": [], "l1_bytes": 0, "est_tokens": 0}
        if root_path.is_dir():
            try:
                children = sorted(root_path.iterdir(), key=lambda item: item.name)
            except OSError:
                children = []
            for child in children:
                if not child.is_dir():
                    continue
                skill = inspect_skill(child, root_id, home, cwd, report)
                if skill is None:
                    continue
                entry["skills"].append(skill)
                entry["l1_bytes"] += skill["l1_bytes"]
                total_l1 += skill["l1_bytes"]
                if skill["linked"]:
                    shared.append({"path": skill["path"], "target": skill["real_path"]})
                else:
                    unique.setdefault(skill["sha"], skill)
                    duplicates.setdefault(skill["sha"], []).append(skill["path"])
        entry["est_tokens"] = round(entry["l1_bytes"] / 4)
        roots.append(entry)

    duplicate_groups = [
        {"sha": sha, "paths": paths} for sha, paths in duplicates.items() if len(paths) > 1
    ]
    for group in duplicate_groups:
        report.add(
            "warn",
            "duplicate-skill",
            "Identical skill content in %d locations" % len(group["paths"]),
            ", ".join(group["paths"]),
        )

    docs: list[dict] = []
    for path in entry_docs(home, cwd):
        text = read_text(path)
        if text is None:
            continue
        size = len(text.encode("utf-8"))
        docs.append({"path": display(path, home, cwd), "bytes": size})
        if size > ENTRY_DOC_LIMIT:
            report.add(
                "warn",
                "bloated-entry-doc",
                "%s is %.1f KB" % (display(path, home, cwd), size / 1024),
                "entry docs are always loaded; move reference material to on-demand files",
            )

    skill_count = sum(len(root["skills"]) for root in roots)
    if skill_count == 0:
        report.add("info", "no-skills", "No skills found in the standard roots")

    unique_l1 = sum(skill["l1_bytes"] for skill in unique.values())
    summary = {
        "skills": skill_count,
        "unique": len(unique),
        "shared": len(shared),
        "l1_bytes": unique_l1,
        "est_tokens": round(unique_l1 / 4),
        "warn": report.count("warn"),
        "info": report.count("info"),
    }
    return {
        "version": VERSION,
        "generated_at": now_iso(),
        "cwd": str(cwd),
        "roots": roots,
        "entry_docs": docs,
        "duplicates": duplicate_groups,
        "shared": shared,
        "summary": summary,
        "findings": report.findings,
    }


def render_text(payload: dict) -> str:
    summary = payload["summary"]
    lines = ["Skill diet — %s" % payload["cwd"], "=" * 64]
    lines.append(
        "L1 static per turn: %d skills · %s bytes · ~%s tokens"
        % (summary["skills"], f"{summary['l1_bytes']:,}", f"{summary['est_tokens']:,}")
    )
    lines.append(
        "unique targets: %d · shared symlinks: %d" % (summary["unique"], summary["shared"])
    )
    lines.append("")
    for root in payload["roots"]:
        if not root["exists"]:
            continue
        lines.append(
            "%-16s %2d skills  %8s B  ~%s tok"
            % (
                root["id"],
                len(root["skills"]),
                f"{root['l1_bytes']:,}",
                f"{root['est_tokens']:,}",
            )
        )
    missing = [root["id"] for root in payload["roots"] if not root["exists"]]
    if missing:
        lines.append("not found: %s" % ", ".join(missing))
    lines.append("")
    if payload["entry_docs"]:
        lines.append("Entry docs (always loaded)")
        for doc in payload["entry_docs"]:
            lines.append("  %-46s %7.1f KB" % (doc["path"], doc["bytes"] / 1024))
        lines.append("")
    if payload["shared"]:
        lines.append("Shared symlinks")
        for item in payload["shared"]:
            lines.append("  %s -> %s" % (item["path"], item["target"]))
        lines.append("")
    if payload["duplicates"]:
        lines.append("Duplicate copies")
        for group in payload["duplicates"]:
            lines.append("  " + " | ".join(group["paths"]))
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read-only audit of the static context cost of installed agent skills."
    )
    parser.add_argument("--cwd", default=os.getcwd(), help="project directory to inspect")
    parser.add_argument("--home", default=None, help="override the home directory (testing)")
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    args = parser.parse_args(argv)

    cwd = Path(args.cwd).expanduser().resolve()
    if not cwd.is_dir():
        parser.error("--cwd is not a directory: %s" % args.cwd)
    home = Path(args.home).expanduser().resolve() if args.home else Path.home()

    payload = build_payload(home, cwd)
    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(render_text(payload))
    return 0


if __name__ == "__main__":
    sys.exit(main())
