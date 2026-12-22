#!/usr/bin/env python3
"""Settings validation for RalphMan.

Split out of the former ``ralphman/settings.py`` monolith. The validation
rules mirror ``ralph.py``'s ``parse_args()``; the defaults they fall back
to live in ``ralphman/settings/defaults.py``. Unknown keys in the input
are ignored, so settings files written by older versions (carrying keys
this version no longer knows) load without error.
"""

from __future__ import annotations

import os
import sys
from urllib.parse import urlparse

# ``shared`` lives at the workspace root (the repo's dual-import
# convention: see ``chat_engine/context.py``).
_WORKSPACE_ROOT = os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))
if _WORKSPACE_ROOT not in sys.path:
    sys.path.insert(0, _WORKSPACE_ROOT)

from shared.skills import is_safe_skill_name  # noqa: E402

from .defaults import LOOP_PROMPT_MAX, default_settings

#: Allowed values for the ``provider`` setting (the API dialect every
#: surface talks to). ``openai-compatible`` stays first: it is the
#: documented fallback for unknown or missing values (see
#: ``shared/api_router.py``), not just the first option.
PROVIDER_CHOICES = ("openai-compatible", "anthropic", "openai-responses")

# Validation rules mirror ralph.py's parse_args().
_INT_FIELDS = ("maxIterations", "maxSteps", "progressSteps", "maxOutput",
               "maxTokens", "contextWindow", "maxWriteSize", "maxEditHunks",
               "readImageMaxSizeMB",
               "chatDuplicateStopAt", "chatImageMaxSizeMB",
               "boardQueryLimit", "boardSearchLimit",
               "progressPromptLimit", "searchContextLines", "searchMaxMatches",
               "searchLineMaxChars", "compactAtPercent",
               "compactSummaryMaxChars", "promptFileLimit",
               "codeToolsMaxFileSize", "codeOutlineMaxEntries",
               "codeSearchDefMaxResults", "codeSearchDefMaxBytes",
               "codeSearchNodeMaxResults", "codeEditNodeMaxReplacements")
_FLOAT_FIELDS = ("commandTimeout", "interval", "pollInterval",
                 "killGraceTimeout", "taskkillTimeout")


def _clean_skills_map(raw, consumer) -> dict:
    """Clean one per-consumer enable map (name -> enable-flag dict).

    Unknown names are KEPT — a disabled entry may reference a skill not
    currently resolvable (e.g. a built-in renamed in a future release)
    — but every name must be a safe single-component skill name, and
    every value is coerced to a boolean with the resolver's semantics
    (``shared/skills.py``): ``False`` (or the string ``"false"``)
    disables, every other value enables. A non-dict value is rejected.
    """
    if not isinstance(raw, dict):
        raise ValueError("skills.%s must be an object mapping names to "
                         "booleans." % consumer)
    clean = {}
    for name, flag in raw.items():
        if not is_safe_skill_name(name):
            raise ValueError(
                "Skill names must be single folder names (letters, "
                "digits, dot, dash, underscore): %r." % (name,))
        clean[name] = not (
            flag is False
            or (isinstance(flag, str)
                and flag.strip().lower() == "false"))
    return clean


def _clean_skills(data, default) -> dict:
    """Clean the ``skills`` settings key (per-consumer enable maps).

    The key holds one enable map per consumer (``chat``, ``loop``, and
    ``subagent``; see ``shared/skills.py``). Every default map is always
    present in the output (absent map -> empty dict). A legacy FLAT map
    (name -> bool entries at the top level) is rejected: the resolver
    ignores flat flags entirely, so persisting them would be dead data
    — the user must re-express preferences per consumer.
    """
    skills = data.get("skills", default)
    if not isinstance(skills, dict):
        raise ValueError("Skills must be an object mapping consumers "
                         "to name -> boolean maps.")
    consumers = {"chat", "loop", "subagent"}
    for key in skills:
        if not isinstance(key, str) or key not in consumers:
            raise ValueError(
                "Skills must map consumer names (%s) to name -> boolean "
                "maps; legacy flat name -> boolean entries are no longer "
                "accepted: %r." % ("/".join(sorted(consumers)), key))
    clean = {}
    for consumer in sorted(consumers):
        raw = skills.get(consumer, default.get(consumer, {}))
        clean[consumer] = _clean_skills_map(raw, consumer)
    return clean


def _clean_skills_dir(data, default) -> str:
    """Clean the ``skillsDir`` settings key (a settings string).

    A non-string value is rejected; a string is kept when non-blank
    after trimming, and falls back to the default when blank (the
    resolver must never point at an unnamed folder).
    """
    value = data.get("skillsDir", default)
    if not isinstance(value, str):
        raise ValueError("Skills folder must be a string.")
    return value.strip() or default


def validate_settings(data) -> dict:
    """Validate a settings dict. Returns a clean dict or raises ValueError.

    Unknown keys are ignored; missing keys fall back to the defaults.
    """
    if not isinstance(data, dict):
        raise ValueError("Settings must be a JSON object.")
    result = default_settings()

    model = data.get("model", result["model"])
    if not isinstance(model, str):
        raise ValueError("Model must be a string.")
    result["model"] = model.strip()

    base_url = data.get("baseUrl", result["baseUrl"])
    if not isinstance(base_url, str) or not base_url.strip():
        raise ValueError("Base URL must be a non-empty string.")
    base_url = base_url.strip()
    parsed = urlparse(base_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("Base URL must be an http(s) URL.")
    result["baseUrl"] = base_url

    provider = data.get("provider", result["provider"])
    if not isinstance(provider, str) or provider.strip() not in PROVIDER_CHOICES:
        raise ValueError("Provider must be one of: %s."
                         % ", ".join(PROVIDER_CHOICES))
    result["provider"] = provider.strip()

    for field in _INT_FIELDS:
        value = data.get(field, result[field])
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("%s must be an integer." % field)
        result[field] = value
    for field in _FLOAT_FIELDS:
        value = data.get(field, result[field])
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("%s must be a number." % field)
        result[field] = value
    verbose = data.get("verbose", result["verbose"])
    if not isinstance(verbose, bool):
        raise ValueError("Verbose must be true or false.")
    result["verbose"] = verbose

    for field in ("codeToolsEnabled", "codeToolsDryRunDefault",
                  "duplicateDetectionEnabled",
                  "chatDuplicateDetectionEnabled"):
        value = data.get(field, result[field])
        if not isinstance(value, bool):
            raise ValueError("%s must be true or false." % field)
        result[field] = value

    chat_prompt = data.get("chatSystemPrompt", result["chatSystemPrompt"])
    if not isinstance(chat_prompt, str):
        raise ValueError("Chat system prompt must be a string.")
    result["chatSystemPrompt"] = chat_prompt.strip()

    skip_dirs = data.get("searchSkipDirs", result["searchSkipDirs"])
    if not isinstance(skip_dirs, list):
        raise ValueError("Search skip dirs must be a list of directory names.")
    clean_dirs = []
    for item in skip_dirs:
        if not isinstance(item, str) or not item.strip():
            raise ValueError("Search skip dirs must be non-empty strings.")
        clean_dirs.append(item.strip())
    result["searchSkipDirs"] = clean_dirs

    ws_langs = data.get("codeToolsWorkspaceLanguages",
                        result["codeToolsWorkspaceLanguages"])
    if ws_langs is not None:
        if not isinstance(ws_langs, list):
            raise ValueError("Workspace languages must be a list of "
                             "file extensions or null.")
        clean_langs = []
        for item in ws_langs:
            if not isinstance(item, str) or not item.strip():
                raise ValueError("Workspace languages must be non-empty "
                                 "strings.")
            clean_langs.append(item.strip())
        ws_langs = clean_langs
    result["codeToolsWorkspaceLanguages"] = ws_langs

    result["skills"] = _clean_skills(data, result["skills"])
    result["skillsDir"] = _clean_skills_dir(data, result["skillsDir"])

    prompt_files = data.get("promptFiles", result["promptFiles"])
    if not isinstance(prompt_files, list):
        raise ValueError("Prompt files must be a list of workspace-relative paths.")
    clean_prompt_files = []
    for item in prompt_files:
        if not isinstance(item, str) or not item.strip():
            raise ValueError("Prompt files must be non-empty strings.")
        item = item.strip()
        if (os.path.isabs(item) or item.startswith("/") or item.startswith("\\")
                or ".." in item.replace("\\", "/").split("/")):
            raise ValueError("Prompt files must be workspace-relative paths "
                             "without '..' components.")
        clean_prompt_files.append(item)
    result["promptFiles"] = clean_prompt_files

    guidance_hint = data.get("projectGuidanceHint", result["projectGuidanceHint"])
    if not isinstance(guidance_hint, str):
        raise ValueError("Project guidance hint must be a string.")
    result["projectGuidanceHint"] = guidance_hint.strip()

    loop_prompt = data.get("loopPrompt", result["loopPrompt"])
    if not isinstance(loop_prompt, str):
        raise ValueError("Loop prompt must be a string.")
    loop_prompt = loop_prompt.strip()
    if not loop_prompt:
        raise ValueError("Loop prompt must not be empty.")
    if len(loop_prompt) > LOOP_PROMPT_MAX:
        raise ValueError("Loop prompt must be at most %d characters."
                         % LOOP_PROMPT_MAX)
    result["loopPrompt"] = loop_prompt

    # Range checks (same rules as ralph.py's parse_args()).
    if result["maxIterations"] < 1:
        raise ValueError("Max iterations must be at least 1.")
    if result["maxSteps"] < 1:
        raise ValueError("Max steps must be at least 1.")
    if result["progressSteps"] < 1:
        raise ValueError("Progress steps must be at least 1.")
    if result["commandTimeout"] <= 0:
        raise ValueError("Command timeout must be positive.")
    if result["maxOutput"] < 500:
        raise ValueError("Max output must be at least 500.")
    if result["maxTokens"] < 1:
        raise ValueError("Max tokens must be at least 1.")
    if result["contextWindow"] < 1:
        raise ValueError("Context window must be at least 1.")
    if result["pollInterval"] <= 0:
        raise ValueError("Poll interval must be positive.")
    if result["killGraceTimeout"] <= 0:
        raise ValueError("Kill grace timeout must be positive.")
    if result["taskkillTimeout"] <= 0:
        raise ValueError("Taskkill timeout must be positive.")
    if result["maxWriteSize"] < 1:
        raise ValueError("Max write size must be at least 1.")
    if result["maxEditHunks"] < 1:
        raise ValueError("Max edit hunks must be at least 1.")
    if result["readImageMaxSizeMB"] < 1:
        raise ValueError("Read image max size must be at least 1 MB.")
    if result["progressPromptLimit"] < 1000:
        raise ValueError("Progress prompt limit must be at least 1000.")
    if result["promptFileLimit"] < 1000:
        raise ValueError("Prompt file limit must be at least 1000.")
    if result["interval"] < 0:
        raise ValueError("Interval must be at least 0.")
    if result["chatDuplicateStopAt"] < 1:
        raise ValueError("Chat duplicate stop threshold must be at least 1.")
    if result["chatImageMaxSizeMB"] < 1:
        raise ValueError("Chat image max size must be at least 1 MB.")
    if result["compactAtPercent"] < 1 or result["compactAtPercent"] > 100:
        raise ValueError("Compact at percent must be between 1 and 100.")
    if result["compactSummaryMaxChars"] < 1000:
        raise ValueError("Compact summary max chars must be at least 1000.")
    if result["boardQueryLimit"] < 1:
        raise ValueError("Board query limit must be at least 1.")
    if result["boardSearchLimit"] < 1:
        raise ValueError("Board search limit must be at least 1.")
    if result["searchContextLines"] < 0:
        raise ValueError("Search context lines must be at least 0.")
    if result["searchMaxMatches"] < 1:
        raise ValueError("Search max matches must be at least 1.")
    if result["searchLineMaxChars"] < 50:
        raise ValueError("Search line max chars must be at least 50.")
    if result["codeToolsMaxFileSize"] < 1:
        raise ValueError("Code tools max file size must be at least 1.")
    if result["codeOutlineMaxEntries"] < 1:
        raise ValueError("Code outline max entries must be at least 1.")
    if result["codeSearchDefMaxResults"] < 1:
        raise ValueError("Code find-def max results must be at least 1.")
    if result["codeSearchDefMaxBytes"] < 500:
        raise ValueError("Code find-def max bytes must be at least 500.")
    if result["codeSearchNodeMaxResults"] < 1:
        raise ValueError("Code find-node max results must be at least 1.")
    if result["codeEditNodeMaxReplacements"] < 1:
        raise ValueError("Code edit-node max replacements must be at least 1.")
    return result
