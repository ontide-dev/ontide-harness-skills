#!/usr/bin/env python3
"""Unit tests for the two read-only audit scripts.

Run from the repository root:
    python3 -m unittest discover -s tests -v

Every fixture is built in a temporary directory, so the tests never read or
modify the machine's real agent configuration.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / "skills" / "harness-doctor" / "scripts" / "audit.py"
DIET = ROOT / "skills" / "skill-diet" / "scripts" / "skill_diet.py"
SECRET = "sk-live-SHOULD-NEVER-PRINT-9f3a"


def run(script: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(script), *args],
        capture_output=True,
        text=True,
        timeout=60,
    )


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class HarnessDoctorTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name)
        self.home = base / "home"
        self.project = base / "project"
        self.project.mkdir(parents=True)

        write(
            self.home / ".claude" / "settings.json",
            json.dumps(
                {
                    "env": {
                        "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "90",
                        "ANTHROPIC_API_KEY": SECRET,
                    },
                    "mcpServers": {
                        "healthy": {"command": sys.executable, "args": ["-c", "pass"]},
                        "broken": {"command": "definitely-not-a-real-binary-xyz"},
                        "off": {
                            "command": "also-definitely-missing-xyz",
                            "enabled": False,
                        },
                    },
                    "hooks": {
                        "PreToolUse": [
                            {
                                "matcher": "Bash",
                                "hooks": [
                                    {"type": "command", "command": "echo pre", "timeout": 10},
                                    {"type": "command", "command": "echo slow"},
                                ],
                            }
                        ],
                        "Stop": [
                            {"hooks": [{"type": "command", "command": "echo stop", "timeout": 5}]}
                        ],
                    },
                }
            ),
        )
        write(
            self.home / ".codex" / "config.toml",
            "\n".join(
                [
                    "[mcp_servers.local]",
                    'command = "python3"',
                    "",
                    "[mcp_servers.local.env]",
                    'API_KEY = "%s"' % SECRET,
                    "",
                    "[mcp_servers.remote]",
                    'url = "https://example.test/mcp"',
                    "",
                    "[mcp_servers.remote.http_headers]",
                    'Authorization = "Bearer %s"' % SECRET,
                    "",
                ]
            ),
        )
        # A dirty working tree for the git check.
        subprocess.run(["git", "init", "-q", str(self.project)], check=False)
        write(self.project / "scratch.txt", "dirty\n")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_json_report_covers_mcp_hooks_context_and_git(self) -> None:
        result = run(
            AUDIT, "--cwd", str(self.project), "--home", str(self.home), "--json"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)

        self.assertEqual(payload["mcp"]["configured"], 5)
        self.assertEqual(payload["mcp"]["enabled"], 4)
        self.assertEqual(payload["mcp"]["disabled"], 1)
        self.assertEqual(payload["mcp"]["broken"], ["broken"])
        names = {server["name"] for server in payload["mcp"]["servers"]}
        self.assertIn("local", names)
        self.assertIn("remote", names)
        self.assertNotIn("local.env", names)
        self.assertNotIn("remote.http_headers", names)

        self.assertEqual(payload["hooks"]["total"], 3)
        self.assertEqual(payload["hooks"]["missing_timeout"], 1)
        self.assertEqual(payload["hooks"]["by_event"]["PreToolUse"], 2)

        self.assertEqual(payload["context"]["claude_autocompact_pct"], 90.0)
        codes = {finding["code"] for finding in payload["findings"]}
        self.assertIn("compact-late", codes)
        self.assertIn("mcp-broken-command", codes)
        self.assertIn("hook-missing-timeout", codes)

        self.assertTrue(payload["git"]["tracked"])
        self.assertGreaterEqual(payload["git"]["paths"], 1)

    def test_text_report_is_readable_and_leaks_nothing(self) -> None:
        result = run(AUDIT, "--cwd", str(self.project), "--home", str(self.home))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Harness health", result.stdout)
        self.assertIn("MCP servers", result.stdout)
        self.assertIn("Read-only audit", result.stdout)
        self.assertNotIn(SECRET, result.stdout)
        self.assertNotIn(SECRET, result.stderr)

    def test_disabled_mcp_with_missing_binary_is_not_flagged(self) -> None:
        result = run(
            AUDIT, "--cwd", str(self.project), "--home", str(self.home), "--json"
        )
        payload = json.loads(result.stdout)
        broken = payload["mcp"]["broken"]
        self.assertNotIn("off", broken)
        self.assertEqual(payload["mcp"]["disabled"], 1)

    def test_clean_machine_produces_no_warnings(self) -> None:
        with tempfile.TemporaryDirectory() as empty:
            empty_path = Path(empty)
            result = run(
                AUDIT,
                "--cwd",
                str(empty_path),
                "--home",
                str(empty_path / "home"),
                "--json",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            payload = json.loads(result.stdout)
            self.assertEqual(payload["mcp"]["configured"], 0)
            self.assertEqual(payload["hooks"]["total"], 0)
            self.assertEqual(payload["summary"]["warn"], 0)


class SkillDietTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name)
        self.home = base / "home"
        self.project = base / "project"
        self.project.mkdir(parents=True)

        self.alpha = (
            "---\nname: alpha\ndescription: Short and focused.\n---\n\n# Alpha\n\nBody.\n"
        )
        write(self.home / ".claude" / "skills" / "alpha" / "SKILL.md", self.alpha)
        write(
            self.home / ".claude" / "skills" / "beta" / "SKILL.md",
            "---\nname: beta\ndescription: %s\n---\n\n# Beta\n" % ("long " * 70),
        )
        write(self.home / ".codex" / "skills" / "alpha-copy" / "SKILL.md", self.alpha)

        link = self.project / ".claude" / "skills" / "alpha-link"
        link.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(self.home / ".claude" / "skills" / "alpha", link)

        write(self.home / ".claude" / "CLAUDE.md", "x" * (17 * 1024))

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_detects_l1_cost_duplicates_links_and_bloat(self) -> None:
        result = run(
            DIET, "--cwd", str(self.project), "--home", str(self.home), "--json"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)

        self.assertEqual(payload["summary"]["skills"], 4)
        self.assertEqual(payload["summary"]["unique"], 2)
        self.assertEqual(payload["summary"]["shared"], 1)
        self.assertEqual(len(payload["duplicates"]), 1)
        self.assertEqual(len(payload["duplicates"][0]["paths"]), 2)

        alpha = next(
            skill
            for root in payload["roots"]
            for skill in root["skills"]
            if skill["name"] == "alpha" and not skill["linked"]
        )
        self.assertEqual(alpha["description_chars"], len("Short and focused."))
        self.assertEqual(
            alpha["l1_bytes"],
            len("alpha") + len("Short and focused."),
        )
        self.assertEqual(payload["summary"]["est_tokens"], round(payload["summary"]["l1_bytes"] / 4))

        codes = {finding["code"] for finding in payload["findings"]}
        self.assertIn("fat-description", codes)
        self.assertIn("duplicate-skill", codes)
        self.assertIn("bloated-entry-doc", codes)

        docs = {doc["path"]: doc["bytes"] for doc in payload["entry_docs"]}
        self.assertTrue(any(size >= 17 * 1024 for size in docs.values()))

    def test_text_report_lists_roots_and_findings(self) -> None:
        result = run(DIET, "--cwd", str(self.project), "--home", str(self.home))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Skill diet", result.stdout)
        self.assertIn("claude-user", result.stdout)
        self.assertIn("Duplicate copies", result.stdout)
        self.assertIn("Read-only audit", result.stdout)
        self.assertNotIn(SECRET, result.stdout)

    def test_empty_home_reports_no_skills(self) -> None:
        with tempfile.TemporaryDirectory() as empty:
            empty_path = Path(empty)
            result = run(
                DIET,
                "--cwd",
                str(empty_path),
                "--home",
                str(empty_path / "home"),
                "--json",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            payload = json.loads(result.stdout)
            self.assertEqual(payload["summary"]["skills"], 0)
            self.assertEqual(payload["summary"]["l1_bytes"], 0)


class RepositoryHygieneTest(unittest.TestCase):
    def test_required_files_exist(self) -> None:
        for relative in [
            "README.md",
            "README.zh-CN.md",
            "LICENSE",
            "skills/harness-doctor/SKILL.md",
            "skills/skill-diet/SKILL.md",
        ]:
            self.assertTrue((ROOT / relative).is_file(), relative)

    def test_scripts_import_only_the_standard_library(self) -> None:
        stdlib = {
            "argparse",
            "hashlib",
            "json",
            "os",
            "re",
            "shutil",
            "subprocess",
            "sys",
            "datetime",
            "pathlib",
            "__future__",
        }
        for script in [AUDIT, DIET]:
            source = script.read_text(encoding="utf-8")
            for line in source.splitlines():
                stripped = line.strip()
                if stripped.startswith("import "):
                    module = stripped.split()[1].split(".")[0]
                    self.assertIn(module, stdlib, "%s imports %s" % (script.name, module))
                elif stripped.startswith("from "):
                    module = stripped.split()[1].split(".")[0]
                    self.assertIn(module, stdlib, "%s imports %s" % (script.name, module))


if __name__ == "__main__":
    unittest.main()
