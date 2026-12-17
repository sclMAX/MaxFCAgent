# SPDX-License-Identifier: LGPL-3.0-only
"""skill_reference: modelling guides for agents, from the core and from workbench adapters (S11)."""

from .. import skill_index
from ..errors import BAD_REFERENCE, ToolError, closest


def _skills(adapters):
    """``{name: (source, path)}``: core skills by file name, then each adapter's skill under the workbench name."""
    skills = {name: ("core", path) for name, path in skill_index.core_skills().items()}
    for adapter in adapters:
        if adapter.skill:
            skills.setdefault(adapter.name, (adapter.name, adapter.skill))
    return skills


def make_skill_reference(adapters):
    def skill_reference(params):
        skills = _skills(adapters)
        name = params.get("name")
        if name is None:
            return {
                "skills": [
                    {"name": n, "source": source, "summary": skill_index.summary(skill_index.read(path))}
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
        return {"name": name, "source": source, "markdown": skill_index.read(path)}

    return skill_reference


def register(registry, adapters):
    registry.register(
        "skill_reference",
        "Modelling guides (skills) for agents, with worked examples: without name, the index of every skill with "
        "its summary (its frontmatter description: when to load it and what it teaches; core skills and workbench "
        "skills under the workbench name); with name, return its markdown. Read the matching skill from the index "
        "before working.",
        {
            "type": "object",
            "additionalProperties": False,
            "properties": {"name": {"type": "string", "description": "Skill name from the list."}},
        },
        make_skill_reference(adapters),
    )
