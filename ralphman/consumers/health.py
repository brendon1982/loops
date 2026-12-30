#!/usr/bin/env python3
"""The shared heartbeat payload builder for durable-queue consumers.

The queue consumers (chat, card-link, subagent worker) each surface the
same cheap health reads — this consumer's cursor, the log's latest seq,
the lag, and the last ids/counters from the most recent pass. The
payload lives here ONCE, keyed by the per-consumer names; each
consumer's ``_health_data`` delegates here with its parameters.
"""

from __future__ import annotations

import logging


def consumer_health_data(consumer, consumer_name: str, log_label: str,
                         id_key: str, last_id: str, ack_key: str) -> dict:
    """The heartbeat payload for one queue consumer.

    ``consumer`` supplies ``_last_message_id``/``_last_run_id`` (per
    ``last_id``), ``_last_processed_seq``, ``_last_pass_acked``, and
    ``_log()``; ``consumer_name`` is the durable-queue cursor name.
    Cheap reads only (the log is local SQLite); a lookup failure
    degrades to ``None`` fields rather than breaking the pass.
    """
    data = {
        id_key: getattr(consumer, last_id),
        "last_processed_seq": consumer._last_processed_seq,
        ack_key: consumer._last_pass_acked,
        "cursor": None,
        "latest_seq": None,
        "lag": None,
    }
    try:
        log = consumer._log()
        cursor = log.get_cursor(consumer_name)
        latest = log.latest_seq()
        data["cursor"] = cursor
        data["latest_seq"] = latest
        data["lag"] = max(0, latest - cursor)
    except Exception:  # noqa: BLE001 - health data is informational
        logging.getLogger("ralphman.%s" % consumer_name).debug(
            "%s: health data lookup failed", log_label, exc_info=True)
    return data
