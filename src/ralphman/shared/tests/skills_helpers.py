"""Shared fixture for the area-split skills test modules.

The skills tests are split by area (resolution vs. settings
consumer-maps); both areas build throwaway workspace skills, so the
fixture lives here and the area modules import it. Extracted from
``test_skills.py`` (the monolith this split preserves test by test).
"""

import os

from ralphman.shared import skills


def make_skill(root: str, name: str, description: str) -> str:
    """Write ``root/name/SKILL.md`` and return the skill folder path."""
    folder = os.path.join(root, name)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, skills.SKILL_FILE), "w",
              encoding="utf-8") as handle:
        handle.write("---\n"
                     "name: %s\n"
                     "description: %s\n"
                     "---\n\n# %s\n\nBody instructions.\n"
                     % (name, description, name))
    return folder
