# SPDX-License-Identifier: LGPL-3.0-only
"""The skill index: each skill's name and its frontmatter description (S7).

Standard library only and no package imports: the chat controller (host tests without FreeCAD) and the stdio MCP
server (host python, loading this file by path) build the same text with it.

A skill is a markdown file that starts with frontmatter::

    ---
    name: <file stem>
    description: "Trigger: <when to load it>. <what it teaches>"
    ---
"""

import glob
import os
import sys

CORE_SKILLS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "skills")


def frontmatter(markdown):
    """The ``key: value`` fields of the leading ``---`` block (quotes around a value removed), or {}."""
    lines = markdown.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    fields = {}
    for line in lines[1:]:
        if line.strip() == "---":
            return fields
        key, sep, value = line.partition(":")
        if sep:
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] == '"':
                value = value[1:-1]
            fields[key.strip()] = value
    return {}  # no closing ---: not frontmatter


def summary(markdown):
    """The frontmatter description; without one, the first line that is not blank and not a heading."""
    description = frontmatter(markdown).get("description")
    if description:
        return description
    for line in markdown.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            return line
    return ""


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def core_skills():
    """``{name: path}`` of the core skills, by file stem."""
    return {os.path.splitext(os.path.basename(p))[0]: p for p in sorted(glob.glob(os.path.join(CORE_SKILLS, "*.md")))}


def index_text(skills=None):
    """The index told to agents: the rule, then one line per skill. ``skills`` is ``{name: summary}``; by default
    the core skills (workbench adapters' skills are listed by skill_reference at runtime)."""
    if skills is None:
        skills = {}
        for name, path in core_skills().items():
            try:
                skills[name] = summary(read(path))
            except Exception as exc:  # advisory text: a bad skill file is left out and logged, never fatal
                sys.stderr.write("maxfcagent skill index: left out %s (%s: %s)\n"
                                 % (os.path.basename(path), type(exc).__name__, exc))
    lines = [
        "Skills are modelling guides with worked examples. Before you work on a task, read the skill whose trigger "
        'matches it: call_command {"command": "skill_reference", "params": {"name": "<name>"}}. skill_reference '
        "without a name lists every skill, including those of installed workbench adapters. Skills:"
    ]
    lines += ["- %s: %s" % (name, skills[name]) for name in sorted(skills)]
    return "\n".join(lines)
