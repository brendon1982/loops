"""Shared token-usage arithmetic for iteration totals (goal T1).

The loop engine, the agent runner, and the Logs screen each used to
compute "iteration token totals" independently, and all three
double-counted: they summed ``prompt_tokens`` across model calls, but
every call re-sends the whole conversation, so the prompt is counted
once per call. A 26-step iteration reported ~450k tokens when the real
context was ~26k and generated output ~5k.

Semantics of the raw OpenAI-style ``usage`` dict attached by
:func:`shared.api_client.chat`:

- ``prompt_tokens`` — the **entire** prompt sent on that call (the
  running context). Grows monotonically within an iteration.
- ``completion_tokens`` — what that call generated. Disjoint across
  calls; the only genuinely additive quantity.
- ``total_tokens`` — ``prompt + completion`` for that call; summing it
  across calls double-counts the prompt.

This module provides the single correct arithmetic:

- :func:`call_usage` normalises one call's usage dict.
- :func:`accumulate` folds calls into a running
  ``{"prompt_max": ..., "completion": ...}`` accumulator.

T2 wires the loop engine and agent runner to these helpers; T3 fixes
the Logs screen's recomputation.
"""


def call_usage(usage) -> dict | None:
    """Normalise one model call's usage dict into ``{"prompt", "completion"}``.

    Returns ``None`` for missing, malformed, or non-numeric usage so the
    caller can skip the call (the skip-don't-zero convention used by
    ``ralphman/loop/engine.py::_usage_total``). ``completion_tokens``
    defaults to 0 when absent, matching that convention; a missing or
    non-numeric ``prompt_tokens`` makes the whole dict unusable.
    """
    if not isinstance(usage, dict):
        return None
    try:
        prompt = int(usage["prompt_tokens"])
        completion = int(usage.get("completion_tokens") or 0)
    except (KeyError, TypeError, ValueError):
        return None
    return {"prompt": prompt, "completion": completion}


def accumulate(total: dict | None, usage) -> dict | None:
    """Fold one call's usage into a running ``{"prompt_max", "completion"}``.

    ``total`` is the accumulator so far (``None`` before the first
    usable call); ``usage`` is the raw usage dict from one model call.
    Returns the new accumulator, or ``None`` when neither the
    accumulator nor this call has reported usable usage.

    ``prompt_max`` is the **max** prompt seen — the peak context size —
    and is deliberately never a sum. Prompt tokens are NOT additive:
    every model call re-sends the whole conversation, so ``prompt_tokens``
    is the running context and grows monotonically within an iteration.
    Summing it across calls counts the same tokens once per call (a
    26-step iteration summed to ~450k when the real context was ~26k).
    Do not "fix" this back to a sum.

    ``completion`` **is** summed: each call's generated tokens are
    disjoint from every other call's.
    """
    call = call_usage(usage)
    if call is None:
        return total
    if total is None:
        return {"prompt_max": call["prompt"], "completion": call["completion"]}
    return {
        "prompt_max": max(total["prompt_max"], call["prompt"]),
        "completion": total["completion"] + call["completion"],
    }
