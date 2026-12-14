#!/usr/bin/env python3
"""Settings validation and review-pipeline resolution for RalphMan.

Split out of the former ``ralphman/settings.py`` monolith. The validation
rules mirror ``ralph.py``'s ``parse_args()``; the defaults they fall back
to live in ``ralphman/settings/defaults.py``.
"""

from __future__ import annotations

import os
from urllib.parse import urlparse

from .defaults import DEFAULTS, LOOP_PROMPT_MAX, default_settings

try:  # package-qualified import (tests, server)
    from shared.constants import DEFAULT_PROGRESS_STEPS
except ImportError:  # running with ralphman/ itself on sys.path
    from constants import DEFAULT_PROGRESS_STEPS

#: Allowed values for the ``provider`` setting (the API dialect every
#: surface talks to).
PROVIDER_CHOICES = ("openai-compatible", "anthropic")

# Validation rules mirror ralph.py's parse_args().
_INT_FIELDS = ("maxIterations", "maxSteps", "progressSteps", "maxOutput",
               "maxTokens", "contextWindow", "maxWriteSize", "maxEditHunks",
               "readImageMaxSizeMB",
               "chatDuplicateStopAt", "chatImageMaxSizeMB",
               "boardQueryLimit", "boardSearchLimit",
               "progressPromptLimit", "searchContextLines", "searchMaxMatches",
               "searchLineMaxChars", "compactAtPercent", "promptFileLimit",
               "codeToolsMaxFileSize", "codeOutlineMaxEntries",
               "codeSearchDefMaxResults", "codeSearchDefMaxBytes",
               "codeSearchNodeMaxResults", "codeEditNodeMaxReplacements")
_FLOAT_FIELDS = ("commandTimeout", "interval", "pollInterval",
                 "killGraceTimeout", "taskkillTimeout")

#: Optional per-step integer caps in a review pipeline step.
_PIPELINE_STEP_INT_FIELDS = ("maxIterations", "maxSteps")
#: Optional per-step progress-phase reservation (steps at the end of
#: each iteration reserved for updating the progress record instead of
#: doing work). ``None`` means "no progress phase".
_PIPELINE_STEP_PROGRESS_FIELD = "progressSteps"


def _validate_pipeline_step(step, index):
    """Validate and normalise one review pipeline step.

    Returns a clean dict with only the known keys. Raises ValueError
    with a step-indexed message on any problem.
    """
    where = "Review pipeline step %d" % index
    if not isinstance(step, dict):
        raise ValueError("%s must be an object." % where)
    name = step.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("%s must have a non-empty name." % where)
    system_prompt = step.get("systemPrompt")
    if not isinstance(system_prompt, str) or not system_prompt.strip():
        raise ValueError("%s '%s' must have a non-empty systemPrompt."
                         % (where, name.strip()))
    model = step.get("model", "")
    if not isinstance(model, str):
        raise ValueError("%s '%s': model must be a string." % (where, name.strip()))
    clean = {
        "name": name.strip(),
        "systemPrompt": system_prompt.strip(),
        "model": model.strip(),
    }
    for field in _PIPELINE_STEP_INT_FIELDS:
        if field not in step:
            continue
        value = step[field]
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("%s '%s': %s must be an integer."
                             % (where, name.strip(), field))
        if value < 1:
            raise ValueError("%s '%s': %s must be at least 1."
                             % (where, name.strip(), field))
        clean[field] = value
    # The per-step progress-phase reservation: a non-negative integer
    # (0 disables the phase for the step); when the step also sets
    # ``maxSteps`` it must leave at least one work step.
    if _PIPELINE_STEP_PROGRESS_FIELD in step:
        value = step[_PIPELINE_STEP_PROGRESS_FIELD]
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("%s '%s': %s must be an integer."
                             % (where, name.strip(),
                                _PIPELINE_STEP_PROGRESS_FIELD))
        if value < 0:
            raise ValueError("%s '%s': %s must be at least 0."
                             % (where, name.strip(),
                                _PIPELINE_STEP_PROGRESS_FIELD))
        max_steps = clean.get("maxSteps")
        if max_steps is not None and value >= max_steps:
            raise ValueError("%s '%s': %s must be less than maxSteps "
                             "(%d) so the work phase is not empty."
                             % (where, name.strip(),
                                _PIPELINE_STEP_PROGRESS_FIELD, max_steps))
        clean[_PIPELINE_STEP_PROGRESS_FIELD] = value
    return clean


def validate_review_pipeline(pipeline):
    """Validate a review pipeline (list of step dicts).

    Returns a new list of normalised steps; raises ValueError on any
    malformed step. An empty list is allowed (no review steps).
    """
    if not isinstance(pipeline, list):
        raise ValueError("Review pipeline must be a list of steps.")
    return [_validate_pipeline_step(step, i)
            for i, step in enumerate(pipeline)]


def resolve_review_pipeline(settings, feature=None):
    """Resolve the review pipeline for a feature.

    Layered resolution (intended design, only the global layer exists
    today):

    1. **Global** — ``settings["reviewPipeline"]`` from the settings
       file (this function's only implemented layer).
    2. **Workspace** — a workspace-level override (e.g. a
       ``reviewPipeline`` key in the workspace's board DB or a
       workspace settings file) that replaces the global pipeline.
       Not implemented yet.
    3. **Per-feature** — a feature-level override stored with the
       feature record that replaces the workspace/global pipeline.
       Not implemented yet; ``feature`` is accepted now so callers can
       pass it without changing signature later.

    Callers must always go through this function (never read
    ``settings["reviewPipeline"]`` directly) so adding the workspace
    and per-feature layers does not change any call site.
    """
    # Global layer only; workspace/per-feature layers are future work.
    return validate_review_pipeline(settings.get("reviewPipeline", []))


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

    for field in ("codeToolsEnabled", "codeToolsDryRunDefault"):
        value = data.get(field, result[field])
        if not isinstance(value, bool):
            raise ValueError("%s must be true or false." % field)
        result[field] = value

    chat_prompt = data.get("chatSystemPrompt", result["chatSystemPrompt"])
    if not isinstance(chat_prompt, str):
        raise ValueError("Chat system prompt must be a string.")
    result["chatSystemPrompt"] = chat_prompt.strip()

    pipeline = data.get("reviewPipeline", result["reviewPipeline"])
    result["reviewPipeline"] = validate_review_pipeline(pipeline)

    max_rounds = data.get("maxPipelineRounds", result["maxPipelineRounds"])
    if isinstance(max_rounds, bool) or not isinstance(max_rounds, int):
        raise ValueError("Max pipeline rounds must be an integer.")
    result["maxPipelineRounds"] = max_rounds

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
    if result["boardQueryLimit"] < 1:
        raise ValueError("Board query limit must be at least 1.")
    if result["boardSearchLimit"] < 1:
        raise ValueError("Board search limit must be at least 1.")
    if result["maxPipelineRounds"] < 1:
        raise ValueError("Max pipeline rounds must be at least 1.")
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