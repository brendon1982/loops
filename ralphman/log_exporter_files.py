#!/usr/bin/env python3
"""The log exporter's file-writing half: JSONL appends and side files.

Extracted from :mod:`log_exporter` so the exporter module stays under
the 500-line limit (AGENTS.md): the file-writing methods
(``_write_side_files`` / ``_build_config`` / ``_append_events`` /
``_write_line``) and the row-shaping helper :func:`_to_event` are one
cohesive group with no dependency on the exporter's flush machinery.
:class:`LogExporterFileWriter` is mixed into
:class:`~ralphman.log_exporter.LogExporter`; the export format is
unchanged.
"""

from __future__ import annotations

import json
import logging
import os

try:
    from ralphman.log_exporter_config import build_config
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import os as _os
    import sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
    from log_exporter_config import build_config

logger = logging.getLogger("ralphman.log-exporter")


def _to_event(row: dict) -> dict:
    """Convert one ``events`` row into the ``.ralph`` JSONL event shape.

    The output matches the format ``ralph/iteration.py`` writes, so the
    Logs view renders exported runs without changes:

    * ``model_message`` becomes ``assistant`` with ``content`` and
      ``tool_calls`` (the engine's normalised call dicts, re-serialised
      as the ``arguments`` JSON strings the old loop wrote);
    * ``tool_call`` is skipped by the exporter (the ``assistant`` event
      built from ``model_message`` already carries the turn's calls);
    * ``system_prompt`` is not an event: it becomes the iteration's
      ``iter-NN.system.txt`` side file.
    """
    kind = row["kind"]
    payload = row["payload"] or {}
    # ``model_message`` is the engine's name for what the old loop
    # logged as ``assistant``; the Logs view renders the latter.
    event = {"event": "assistant" if kind == "model_message" else kind,
             "iteration": row["iteration"]}
    if row["step"] is not None:
        event["step"] = row["step"]
    if kind == "model_message":
        event["content"] = payload.get("content", "")
        calls = []
        for call in payload.get("tool_calls") or []:
            function = call.get("function") or {}
            arguments = function.get("arguments")
            if isinstance(arguments, (dict, list)):
                arguments = json.dumps(arguments, ensure_ascii=False)
            calls.append({
                "id": call.get("id"),
                "type": call.get("type", "function"),
                "function": {
                    "name": function.get("name"),
                    "arguments": arguments,
                },
            })
        event["tool_calls"] = calls
        # Carry usage through exactly like ``ralph/iteration.py`` does
        # for native runs (``message.get("usage")``): the key is always
        # present, ``None`` when the payload has no usage, so exported
        # and native ``assistant`` events stay shape-identical.
        event["usage"] = payload.get("usage")
    elif kind == "tool_call":
        # Folded into the assistant event by the exporter; never emitted
        # on its own.
        event["call_id"] = payload.get("call_id")
        event["name"] = payload.get("name")
        event["command"] = payload.get("command")
    else:
        for key, value in payload.items():
            event[key] = value
    return event


class LogExporterFileWriter:
    """Mixin: turns flushed event batches into files under the run dir."""

    def _write_side_files(self, run_dir: str, card: dict,
                          events: list[dict],
                          run_id: str | None = None) -> None:
        """Write ``config.json`` and any ``iter-NN.system.txt`` files.

        Both are rewritten from the current event batch when the source
        data is present; existing files are otherwise left untouched so
        a re-export never clobbers what a previous pass wrote.
        """
        config_path = os.path.join(run_dir, "config.json")
        if not os.path.isfile(config_path):
            config = self._build_config(card, run_id)
            if config is not None:
                with open(config_path, "w", encoding="utf-8") as handle:
                    handle.write(json.dumps(config, indent=2) + "\n")
        seen = set()
        for event in events:
            if event["kind"] != "system_prompt" or event["iteration"] is None:
                continue
            number = event["iteration"]
            if number in seen:
                continue
            seen.add(number)
            path = os.path.join(run_dir, "iter-%02d.system.txt" % number)
            if os.path.isfile(path):
                continue
            content = event["payload"].get("content", "")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(content)

    @staticmethod
    def _build_config(card: dict,
                      run_id: str | None = None) -> dict | None:
        """The run's ``config.json`` content (see ``log_exporter_config``)."""
        return build_config(card, run_id=run_id)

    def _append_events(self, run_dir: str, events: list[dict]) -> None:
        """Append the batch's events into per-iteration JSONL files.

        ``tool_call`` events are skipped (the ``assistant`` event built
        from ``model_message`` already carries the turn's calls, matching
        the old loop's one-assistant-event-per-turn shape);
        ``system_prompt`` events are skipped (they live in the side
        files). Events with no iteration number go to ``iter-00.jsonl``.
        """
        handles: dict = {}
        try:
            for event in events:
                kind = event["kind"]
                if kind == "system_prompt":
                    continue
                number = event["iteration"] or 0
                if kind == "tool_call":
                    # Skipped: the engine's ``model_message`` already
                    # carries the turn's tool calls, and the old loop
                    # logged one assistant event per turn with the calls
                    # embedded — a separate tool_call line would
                    # duplicate them.
                    continue
                if kind == "model_message":
                    self._write_line(handles, run_dir, number,
                                     _to_event(event))
                    continue
                self._write_line(handles, run_dir, number, _to_event(event))
        finally:
            for handle in handles.values():
                handle.close()

    @staticmethod
    def _write_line(handles: dict, run_dir: str, number: int,
                    event: dict) -> None:
        """Append one event line, opening the iteration file on demand.

        File handles are cached per iteration number.
        """
        handle = handles.get(number)
        if handle is None:
            path = os.path.join(run_dir, "iter-%02d.jsonl" % number)
            handle = open(path, "a", encoding="utf-8")
            handles[number] = handle
        handle.write(json.dumps(event, ensure_ascii=False) + "\n")
