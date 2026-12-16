# SPDX-License-Identifier: LGPL-3.0-only
"""skill_reference: modelling guides for agents, from the core and from workbench adapters (S11)."""

import glob
import os

from ..errors import BAD_REFERENCE, ToolError, closest

CORE_SKILLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills")


def _skills(adapters):
    """``{name: (source, path)}``: core skills by file name, then each adapter's skill under the workbench name."""
    skills = {}
    for path in sorted(glob.glob(os.path.join(CORE_SKILLS, "*.md"))):
        skills[os.path.splitext(os.path.basename(path))[0]] = ("core", path)
    for adapter in adapters:
        if adapter.skill:
            skills.setdefault(adapter.name, (adapter.name, adapter.skill))
    return skills


def _read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def _summary(markdown):
    """The first line that is not blank and not a heading."""
    for line in markdown.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            return line
    return ""


def make_skill_reference(adapters):
    def skill_reference(params):
        skills = _skills(adapters)
        name = params.get("name")
        if name is None:
            return {
                "skills": [
                    {"name": n, "source": source, "summary": _summary(_read(path))}
                    for n, (source, path) in sorted(skills.items())
                ]
            }
        if name not in skills:
            near = closest(name, skills)
            options = sorted(skills)
            raise ToolError(
                BAD_REFERENCE,
                "params.name: no skill %r; closest: %s; options: %s" % (name, ", ".join(near) or "none", ", ".join(options)),
                {"path": "params.name", "closest": near, "options": options},
            )
        source, path = skills[name]
        return {"name": name, "source": source, "markdown": _read(path)}

    return skill_reference


def register(registry, adapters):
    registry.register(
        "skill_reference",
        "Modelling guides (skills) for agents, with worked examples: without name, list every skill with a "
        "one-line summary (core skills such as partdesign, and workbench skills under the workbench name); with "
        "name, return its markdown. Read the partdesign skill before modelling parts and the techdraw skill before "
        "drawing them.",
        {
            "type": "object",
            "additionalProperties": False,
            "properties": {"name": {"type": "string", "description": "Skill name from the list."}},
        },
        make_skill_reference(adapters),
    )
