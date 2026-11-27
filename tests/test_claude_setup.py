"""Checks that the Claude Code setup is whole: settings, hooks, rules, skills and agents."""

import json
import os
import re
import subprocess
from pathlib import Path
from typing import TypeIs

import pytest

from hook_io import JsonObject, field, read_event

ROOT = Path(__file__).resolve().parents[1]
CLAUDE = ROOT / ".claude"
HOOK_FILE = re.compile(r"\.claude/hooks/(\w+)\.py")
MAKE_RULE = re.compile(r"^Bash\(make ([^)*]+)\)$")
PRINCIPLES = (
    "Open for extension, closed for modification.",
    "State machines are explicit.",
    "The database decides; the broker only delivers.",
    "Repositories return DTOs",
    "Platform code knows nothing about a workflow's domain.",
    "The simplest design that works, in small readable pieces.",
    "Strict by default.",
    "Tests run against the real Postgres and RabbitMQ.",
)
# An event each hook can answer quickly without changing anything.
SMOKE_EVENTS: dict[str, dict[str, object]] = {
    "guard_files": {"tool_input": {"file_path": str(ROOT / "core" / "clock.py")}},
    "bash_guard": {"cwd": str(ROOT), "tool_input": {"command": "make lint"}},
    "format_file": {"tool_input": {"file_path": str(ROOT / "CLAUDE.md")}},
    "verify_turn": {"stop_hook_active": True},
    "statusline": {"workspace": {"project_dir": str(ROOT)}, "model": {"display_name": "Opus"}},
}


def load_settings() -> JsonObject:
    """`.claude/settings.json`, parsed the way the hooks parse their events."""
    with (CLAUDE / "settings.json").open() as settings:
        return read_event(settings)


def is_list(value: object) -> TypeIs[list[object]]:
    """A JSON array, whose items are plain values still to be checked."""
    return isinstance(value, list)


def strings_at(value: object, key: str) -> list[str]:
    """Every string stored under `key` anywhere in a parsed JSON value."""
    found: list[str] = []
    if isinstance(value, JsonObject):
        for name, item in value.items():
            if name == key and isinstance(item, str):
                found.append(item)
            found.extend(strings_at(item, key))
    elif is_list(value):
        for item in value:
            found.extend(strings_at(item, key))
    return found


def permission_rules(kind: str) -> list[str]:
    """The allow, ask or deny rules."""
    rules = field(load_settings(), "permissions", kind)
    assert is_list(rules)
    return [rule for rule in rules if isinstance(rule, str)]


def commands() -> list[str]:
    """Every hook command, and the status line's."""
    return strings_at(load_settings(), "command")


def make_targets() -> set[str]:
    """The targets the Makefile defines."""
    text = (ROOT / "Makefile").read_text()
    return set(re.findall(r"^([a-z][a-z0-9-]*):", text, flags=re.MULTILINE))


def frontmatter(path: Path) -> set[str]:
    """The keys of a Markdown file's frontmatter block."""
    text = path.read_text()
    assert text.startswith("---\n"), f"{path} has no frontmatter"
    block = text[4 : text.index("\n---\n", 4)]
    return set(re.findall(r"^([a-zA-Z-]+):", block, flags=re.MULTILINE))


def test_settings_parse_and_every_hook_command_names_a_file() -> None:
    """Each command runs a hook file that exists, and every hook file is used."""
    settings = load_settings()
    assert set(settings) >= {"$schema", "permissions", "hooks", "statusLine", "attribution"}
    assert settings["attribution"] == {"commit": "", "pr": ""}
    named: set[str] = set()
    for command in commands():
        match = HOOK_FILE.search(command)
        assert match is not None, command
        assert (CLAUDE / "hooks" / f"{match[1]}.py").is_file(), command
        assert "uv run --quiet python" in command
        named.add(match[1])
    hooks = {path.stem for path in (CLAUDE / "hooks").glob("*.py")} - {"hook_io", "suppressions"}
    assert named == hooks


@pytest.mark.parametrize("hook", sorted(SMOKE_EVENTS))
def test_every_hook_command_runs(hook: str) -> None:
    """The commands in settings.json run as written, from the project directory."""
    command = next(command for command in commands() if f"/{hook}.py" in command)
    done = subprocess.run(
        ["/bin/sh", "-c", command],
        cwd=ROOT,
        input=json.dumps(SMOKE_EVENTS[hook]),
        capture_output=True,
        text=True,
        env={**os.environ, "CLAUDE_PROJECT_DIR": str(ROOT)},
        check=False,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith("dagrunner · ") if hook == "statusline" else not done.stdout


def test_every_allowed_make_target_exists() -> None:
    """A `make` rule in the permissions names targets the Makefile has."""
    targets = make_targets()
    rules = [*permission_rules("allow"), *permission_rules("ask")]
    allowed = [match[1] for rule in rules if (match := MAKE_RULE.match(rule))]
    assert allowed
    for words in allowed:
        assert set(words.split()) <= targets, words


def test_env_and_key_files_cannot_be_read() -> None:
    """Secrets are denied to the Read tool and never allowed anywhere; the example stays readable.

    Claude Code checks deny rules before allow rules, so an allow cannot carve
    `.env.example` out of a broad `.env.*` deny: the local variants are listed instead.
    """
    deny = set(permission_rules("deny"))
    assert {"Read(./.env)", "Read(./**/.env)", "Read(./**/*.pem)", "Read(./**/*.key)"} <= deny
    assert {"Read(./**/.env.local)", "Read(./**/.env.*.local)"} <= deny
    assert not [rule for rule in deny if "example" in rule or rule.endswith(".env.*)")]
    assert not [rule for rule in permission_rules("allow") if ".env" in rule or ".pem" in rule]


def test_only_creating_and_listing_worktrees_runs_without_a_prompt() -> None:
    """`wt switch --create` and `wt list` are allowed; other wt commands ask."""
    wt = [rule for rule in permission_rules("allow") if rule.startswith("Bash(wt ")]
    assert sorted(wt) == ["Bash(wt list*)", "Bash(wt switch --create *)"]


def test_the_verifier_changes_no_files() -> None:
    """The verifier runs `make lint` for formatting, never `make format`."""
    assert "make format" not in (CLAUDE / "agents" / "verifier.md").read_text()
    skill = (CLAUDE / "skills" / "verify" / "SKILL.md").read_text()
    assert "The verifier agent skips this step" in skill


def test_commits_pushes_and_destructive_commands_ask() -> None:
    """The actions I approve one at a time are asked about."""
    ask = set(permission_rules("ask"))
    expected = {"Bash(git commit*)", "Bash(git push*)", "Bash(git reset --hard*)"}
    assert expected | {"Bash(git clean*)", "Bash(make down*)"} <= ask


def test_every_rule_skill_and_agent_has_its_frontmatter() -> None:
    """Rules carry `paths`; skills `name` and `description`; agents `tools` and `model` too."""
    rules = sorted((CLAUDE / "rules").glob("*.md"))
    skills = sorted((CLAUDE / "skills").glob("*/SKILL.md"))
    agents = sorted((CLAUDE / "agents").glob("*.md"))
    assert (len(rules), len(skills), len(agents)) == (7, 5, 4)
    for rule in rules:
        assert frontmatter(rule) == {"paths"}, rule
    for skill in skills:
        assert {"name", "description"} <= frontmatter(skill), skill
        assert skill.read_text().split("name: ")[1].split("\n")[0] == skill.parent.name
    for agent in agents:
        assert {"name", "description", "tools", "model"} <= frontmatter(agent), agent


def test_claude_md_keeps_prose_lines_short_and_states_the_commit_rule() -> None:
    """Prose wraps at 100 characters, and work lands as small commits straight to master."""
    text = (ROOT / "CLAUDE.md").read_text()
    long_lines = [
        line for line in text.splitlines() if len(line) > 100 and not line.startswith("|")
    ]
    assert long_lines == []
    assert "small Conventional Commits straight to `master`" in text
    assert "pull request" not in text


def test_claude_md_names_every_make_target_every_skill_and_the_eight_principles() -> None:
    """CLAUDE.md is the map: commands, skills, agents and the principles in order."""
    text = (ROOT / "CLAUDE.md").read_text()
    for target in make_targets():
        assert f"make {target}" in text, target
    for skill in (CLAUDE / "skills").iterdir():
        assert f"`{skill.name}`" in text, skill.name
    for agent in (CLAUDE / "agents").glob("*.md"):
        assert f"`{agent.stem}`" in text, agent.stem
    numbered = [f"{index}. **{principle}" for index, principle in enumerate(PRINCIPLES, 1)]
    positions = [text.index(line) for line in numbered]
    assert positions == sorted(positions)
