"""The ``read_image`` tool slot: spec only, gated by provider capability.

The spec exists so the registries can *gate the slot* — include it in
the tool list only when the provider accepts images in tool-result
content (:attr:`shared.provider_capabilities.ProviderCapabilities.
tool_result_images`). The implementation lands with the image-loading
work; until then the dispatch has no branch for it, and a stray call
would be reported as an unknown tool by ``tools/core/dispatch.py``
(the spec is never offered to a capable provider yet, so this cannot
happen in practice).
"""

from __future__ import annotations

TOOL_NAME = "read_image"

TOOL_SPEC = {
    "type": "function",
    "short_description": "read an image file so the model can see it",
    "function": {
        "name": TOOL_NAME,
        "description": (
            "Read an image file (PNG, JPEG, GIF, or WebP) and return it "
            "so the model can see its contents. Use this instead of "
            "read_file for image files — read_file returns raw bytes, "
            "which cannot be inspected."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the image file, relative to "
                                   "the workspace or absolute.",
                },
            },
            "required": ["path"],
        },
    },
}