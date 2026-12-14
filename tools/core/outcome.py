"""The shared tool-call result type.

``ToolOutcome`` is the single result shape every tool dispatch returns
(``tools/core/dispatch.py`` builds the dispatch function; the registries
re-export the type). Keeping it in its own module avoids an import
cycle between the dispatch and labelling modules.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class ToolOutcome:
    """Result of executing one tool call.

    ``images`` carries the image payloads a tool wants the model to
    see alongside its text ``result`` (currently only ``read_image``
    produces them): a list of dicts shaped
    ``{"name": ..., "mime": ..., "data": <base64 str>}``. It defaults
    to ``None`` — every other tool leaves it unset and ``result``
    stays the plain string channel.
    """

    result: str
    exit_code: int | None
    duration_s: float
    timed_out: bool
    command: str
    metadata: dict
    images: list | None = None


