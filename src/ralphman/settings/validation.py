#!/usr/bin/env python3
"""Settings validation for RalphMan.

Split out of the former ``ralphman/settings.py`` monolith. The validation
rules mirror ``ralph.py``'s ``parse_args()``; the defaults they fall back
to live in ``ralphman/settings/defaults.py``. Unknown keys in the input
are ignored, so settings files written by older versions (carrying keys
this version no longer knows) load without error.
"""

from __future__ import annotations

import copy
import os
from urllib.parse import urlparse

from ralphman.shared.skills import is_safe_skill_name

from .defaults import LOOP_PROMPT_MAX, default_settings

#: Allowed values for the ``provider`` setting (the API dialect every
#: surface talks to). ``openai-compatible`` stays first: it is the
#: documented fallback for unknown or missing values (see
#: ``shared/api_router.py``), not just the first option.
PROVIDER_CHOICES = ("openai-compatible", "anthropic", "openai-responses")

#: Allowed values for the ``compactMode`` setting (the compaction
#: API-view mode; see ``ralphman/chat_engine/context.py``).
#: ``strip`` stays first: it is the default and the fallback the engine
#: applies to any missing/malformed value.
#:
#: Adding a compaction mode touches exactly these places:
#:   1. a new entry here (and in ``ralphman/settings/defaults.py`` only
#:      when the default mode itself changes);
#:   2. the view the mode selects, implemented where the compact view is
#:      built (``ralphman/chat_engine/context.py``); the engine resolves
#:      anything but the exact mode it knows to ``strip``;
#:   3. the mode-selected spec description in ``tools/chat_support/compact.py``
#:      (``TOOL_SPEC_DESCRIPTIONS``) and the mode-selected system note
#:      (``ralphman/chat_engine/prompt_constants.py``);
#:   4. client touchpoints — an ``<option>`` in
#:      ``ralphman/static/partials/view-settings.html`` next to
#:      ``setting-compact-mode``, an entry in ``COMPACT_MODES`` in
#:      ``ralphman/static/js/settings-validation.js``, and the matching
#:      fixture/el entries in ``ralphman/tests/settings-test-helpers.js``.
COMPACT_MODE_CHOICES = ("strip", "placeholder", "truncate")

#: Allowed values for the three thinking-level settings
#: (``loopThinkingLevel`` / ``chatThinkingLevel`` /
#: ``subagentThinkingLevel``). ``auto`` stays first: it is the default
#: and means unset — the consumer binds no reasoning field and the
#: clients omit every reasoning field from the wire payload entirely.
#: ``none`` is distinct: it maps to the reasoning module's explicit
#: disable spelling (the wire-level members live in
#: ``shared/reasoning.REASONING_EFFORTS``, which has no ``auto``).
#: Mirrored client-side in ``static/js/settings-validation.js``.
THINKING_LEVELS = ("auto", "none", "low", "medium", "high")

#: Allowed values for the ``dateFormat`` setting (how the UI renders
#: dates/times). ``""`` stays first: it is the default and keeps the
#: browser-locale rendering (``Date.toLocaleDateString()`` +
#: ``toLocaleTimeString()``). ``"iso"`` renders a fixed UTC
#: ``YYYY-MM-DD HH:MM:SS``. Mirrored client-side in
#: ``static/js/settings-validation.js``; consumed by ``formatDate`` in
#: ``static/js/format.js`` (the value reaches it via the page render,
#: see ``server_support.index_render._render_index``).
DATE_FORMAT_CHOICES = ("", "iso")

# Validation rules mirror ralph.py's parse_args().
_INT_FIELDS = ("maxIterations", "maxSteps", "progressSteps", "maxOutput",
               "maxTokens", "contextWindow", "maxWriteSize", "maxEditHunks",
               "readImageMaxSizeMB",
               "chatImageMaxSizeMB",
               "boardQueryLimit", "boardSearchLimit",
               "boardToolMaxChars",
               "progressPromptLimit", "searchContextLines", "searchMaxMatches",
               "searchLineMaxChars",
               "compactSummaryMaxChars", "promptFileLimit",
               "codeToolsMaxFileSize", "codeOutlineMaxEntries",
               "codeSearchDefMaxResults", "codeSearchDefMaxBytes",
               "codeSearchNodeMaxResults", "codeEditNodeMaxReplacements",
               # The three Anthropic thinking token budgets are plain
               # integers; the minimum stays 1 (a budget is a token
               # count with no documented lower floor — the existing
               # numeric precedent of floor-at-1024-style knobs is
               # deliberately not copied; the Anthropic client only
               # requires budget < max_tokens, enforced downstream).
               "anthropicThinkingBudgetLow", "anthropicThinkingBudgetMedium",
               "anthropicThinkingBudgetHigh")
_FLOAT_FIELDS = ("commandTimeout", "interval", "pollInterval",
                 "killGraceTimeout", "taskkillTimeout")

#: Minimum-value range checks for numeric settings, in the order the
#: original inline checks ran. Each entry is ``(field, minimum,
#: positive)``: reject ``value < minimum``, and for ``positive`` fields
#: reject ``value <= 0`` with the "must be positive" wording (minimum
#: is 0 for those). Extracted from ``validate_settings`` to keep its
#: complexity budget for structure, not bookkeeping.
_MIN_FIELD_LIMITS = (
    ("maxIterations", 1, False),
    ("maxSteps", 1, False),
    ("progressSteps", 1, False),
    ("commandTimeout", 0, True),
    ("maxOutput", 500, False),
    ("maxTokens", 1, False),
    ("contextWindow", 1, False),
    ("pollInterval", 0, True),
    ("killGraceTimeout", 0, True),
    ("taskkillTimeout", 0, True),
    ("maxWriteSize", 1, False),
    ("maxEditHunks", 1, False),
    ("readImageMaxSizeMB", 1, False),
    ("progressPromptLimit", 1000, False),
    ("promptFileLimit", 1000, False),
    ("interval", 0, False),
    ("chatImageMaxSizeMB", 1, False),
    ("boardQueryLimit", 1, False),
    ("boardSearchLimit", 1, False),
    ("boardToolMaxChars", 1000, False),
    ("searchContextLines", 0, False),
    ("searchMaxMatches", 1, False),
    ("searchLineMaxChars", 50, False),
    ("codeToolsMaxFileSize", 1, False),
    ("codeOutlineMaxEntries", 1, False),
    ("codeSearchDefMaxResults", 1, False),
    ("codeSearchDefMaxBytes", 500, False),
    ("codeSearchNodeMaxResults", 1, False),
    ("codeEditNodeMaxReplacements", 1, False),
    ("anthropicThinkingBudgetLow", 1, False),
    ("anthropicThinkingBudgetMedium", 1, False),
    ("anthropicThinkingBudgetHigh", 1, False),
)

#: Human-facing label per min-limit field, used in the rejection message.
_MIN_FIELD_LABELS = {
    "maxIterations": "Max iterations",
    "maxSteps": "Max steps",
    "progressSteps": "Progress steps",
    "commandTimeout": "Command timeout",
    "maxOutput": "Max output",
    "maxTokens": "Max tokens",
    "contextWindow": "Context window",
    "pollInterval": "Poll interval",
    "killGraceTimeout": "Kill grace timeout",
    "taskkillTimeout": "Taskkill timeout",
    "maxWriteSize": "Max write size",
    "maxEditHunks": "Max edit hunks",
    "readImageMaxSizeMB": "Read image max size",
    "progressPromptLimit": "Progress prompt limit",
    "promptFileLimit": "Prompt file limit",
    "interval": "Interval",
    "chatImageMaxSizeMB": "Chat image max size",
    "boardQueryLimit": "Board query limit",
    "boardSearchLimit": "Board search limit",
    "boardToolMaxChars": "Board tool max chars",
    "searchContextLines": "Search context lines",
    "searchMaxMatches": "Search max matches",
    "searchLineMaxChars": "Search line max chars",
    "codeToolsMaxFileSize": "Code tools max file size",
    "codeOutlineMaxEntries": "Code outline max entries",
    "codeSearchDefMaxResults": "Code find-def max results",
    "codeSearchDefMaxBytes": "Code find-def max bytes",
    "codeSearchNodeMaxResults": "Code find-node max results",
    "codeEditNodeMaxReplacements": "Code edit-node max replacements",
    "anthropicThinkingBudgetLow": "Anthropic thinking budget low",
    "anthropicThinkingBudgetMedium": "Anthropic thinking budget medium",
    "anthropicThinkingBudgetHigh": "Anthropic thinking budget high",
}


def _check_min_limits(result) -> None:
    """Enforce the per-field minimums from ``_MIN_FIELD_LIMITS``.

    Positive-contract fields reject ``value <= 0`` with "must be
    positive"; everything else rejects ``value < minimum`` with "must
    be at least N". Two fields carry an " MB" unit in the message.
    """
    for field, minimum, positive in _MIN_FIELD_LIMITS:
        value = result[field]
        if positive:
            if value <= 0:
                raise ValueError("%s must be positive."
                                 % _MIN_FIELD_LABELS[field])
        elif value < minimum:
            unit = " MB" if field.endswith("SizeMB") else ""
            raise ValueError("%s must be at least %d%s."
                             % (_MIN_FIELD_LABELS[field], minimum, unit))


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


def _clean_ceiling_tools(raw) -> dict:
    """Clean the ``resultCeiling.tools`` override map.

    Every value is an integer of at least 1000 (the floor the flat
    ``boardToolMaxChars`` key already carries — the same unit, the same
    floor), or ``null`` for an explicit per-tool opt-out. Booleans and
    non-integers are rejected.
    """
    if not isinstance(raw, dict):
        raise ValueError(
            "toolPolicy.resultCeiling.tools must be an object mapping "
            "tool names to char counts or null.")
    clean = {}
    for name, value in raw.items():
        if value is None:
            clean[name] = None
            continue
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(
                "toolPolicy.resultCeiling.tools entries must be integers "
                "or null.")
        if value < 1000:
            raise ValueError(
                "toolPolicy.resultCeiling.tools entries must be at least "
                "1000.")
        clean[name] = value
    return clean


def _clean_ceiling(raw, default) -> dict:
    """Clean the ``toolPolicy.resultCeiling`` member options.

    ``chars`` is an integer of at least 1000 (the flat
    ``boardToolMaxChars`` floor) or ``null`` (disabled); ``tools`` is
    the per-tool override map. An explicit ``null`` member disables
    the whole member.
    """
    if raw is None:
        return {"chars": None, "tools": {}}
    if not isinstance(raw, dict):
        raise ValueError(
            "toolPolicy.resultCeiling must be an object or null.")
    chars = raw.get("chars", default.get("chars"))
    if chars is not None:
        if isinstance(chars, bool) or not isinstance(chars, int):
            raise ValueError(
                "toolPolicy.resultCeiling.chars must be an integer or "
                "null.")
        if chars < 1000:
            raise ValueError(
                "toolPolicy.resultCeiling.chars must be at least 1000.")
    tools = _clean_ceiling_tools(
        raw.get("tools", default.get("tools", {})))
    return {"chars": chars, "tools": tools}


def _clean_progress_read(raw, default) -> dict:
    """Clean the ``toolPolicy.progressRead`` member options.

    ``chars`` is an integer of at least 1000 (the progress-read cap
    measures a stored record; the floor matches the ceiling member) or
    ``null`` (the tool module's default cap applies).
    """
    if raw is None:
        return {"chars": None}
    if not isinstance(raw, dict):
        raise ValueError("toolPolicy.progressRead must be an object or null.")
    chars = raw.get("chars", default.get("chars"))
    if chars is not None:
        if isinstance(chars, bool) or not isinstance(chars, int):
            raise ValueError(
                "toolPolicy.progressRead.chars must be an integer or null.")
        if chars < 1000:
            raise ValueError(
                "toolPolicy.progressRead.chars must be at least 1000.")
    return {"chars": chars}


def _clean_tool_policy(data, default) -> dict:
    """Clean the ``toolPolicy`` settings key (the policy-block surface).

    An explicit ``null`` block falls back to the full default (an
    unconfigured file keeps today's behavior). Unknown member keys are
    ignored — the same tolerance the rest of the validator follows.
    """
    raw = data.get("toolPolicy", default)
    if raw is None:
        return copy.deepcopy(default)
    if not isinstance(raw, dict):
        raise ValueError(
            "toolPolicy must be an object mapping member names to "
            "their options, or null.")
    ceiling_default = default.get("resultCeiling", {})
    progress_default = default.get("progressRead", {})
    return {
        "resultCeiling": _clean_ceiling(
            raw.get("resultCeiling"), ceiling_default),
        "progressRead": _clean_progress_read(
            raw.get("progressRead"), progress_default),
    }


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

    for field in ("loopThinkingLevel", "chatThinkingLevel",
                  "subagentThinkingLevel"):
        value = data.get(field, result[field])
        if (not isinstance(value, str)
                or value.strip() not in THINKING_LEVELS):
            raise ValueError("Thinking level must be one of: %s."
                             % ", ".join(THINKING_LEVELS))
        result[field] = value.strip()

    compact_mode = data.get("compactMode", result["compactMode"])
    if (not isinstance(compact_mode, str)
            or compact_mode.strip() not in COMPACT_MODE_CHOICES):
        raise ValueError("Compact mode must be one of: %s."
                         % ", ".join(COMPACT_MODE_CHOICES))
    result["compactMode"] = compact_mode.strip()

    date_format = data.get("dateFormat", result["dateFormat"])
    if (not isinstance(date_format, str)
            or date_format.strip() not in DATE_FORMAT_CHOICES):
        raise ValueError("Date format must be one of: %s."
                         % ", ".join(repr(choice)
                                     for choice in DATE_FORMAT_CHOICES))
    result["dateFormat"] = date_format.strip()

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

    result["toolPolicy"] = _clean_tool_policy(data, result["toolPolicy"])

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

    # Range checks (same rules as ralph.py's parse_args()): per-field
    # minimums live in ``_MIN_FIELD_LIMITS``; the ranged percentages
    # stay inline.
    _check_min_limits(result)
    if result["compactSummaryMaxChars"] < 1000:
        raise ValueError("Compact summary max chars must be at least 1000.")
    return result
