"""Scheduler wiring (in-server thread).

Section extracted from ``server.py``: the loop
settings builder, the production card-loop runner, the lazily built
scheduler/log-exporter threads, and the scheduler start/stop/status
helpers. Path/store access goes through ``paths``.

Split into focused submodules (file-size guardrail):

* :mod:`scheduler_service.loop_runner` — loop instruction resolution,
  the settings builder, the card-loop runner, shell detection;
* :mod:`scheduler_service.services` — the lazily built service threads
  (scheduler, coordinator, consumers, log exporter) and hook wiring;
* :mod:`scheduler_service.status` — the status API serialisers;
* :mod:`scheduler_service.lifecycle` — start/stop/status control.

This package re-exports every public entry point, so
``import scheduler_service`` keeps working unchanged.
"""

from .loop_runner import (
    _build_loop_settings,
    _detect_chat_shell,
    _run_card_loop,
    resolve_loop_instructions,
)
from .subagent_service import (
    _start_subagent_worker,
    get_subagent_worker,
)
from .services import (
    _start_card_link_consumer,
    _start_chat_consumer,
    _start_watch_dispatcher,
    start_browser_heartbeat,
    stop_browser_heartbeat,
    _stop_current_loop,
    _wire_coordinator_hooks,
    get_card_link_consumer,
    get_chat_consumer,
    get_health_aggregator,
    run_stuck_chat_sweep,
    run_watchdog_pass,
    start_watchdog,
    get_coordinator,
    get_log_exporter,
    get_scheduler,
    get_watch_dispatcher,
)
from .status import (
    _blocked_cards_payload,
    coordinator_status_payload,
    scheduler_status,
)
from .lifecycle import (
    coordinator_start,
    coordinator_stop,
    scheduler_force_progress_current,
    scheduler_start,
    scheduler_stop,
    scheduler_stop_current,
    system_start,
    system_status,
    system_stop,
)

__all__ = [
    "_blocked_cards_payload",
    "_build_loop_settings",
    "_detect_chat_shell",
    "_run_card_loop",
    "_start_card_link_consumer",
    "_start_chat_consumer",
    "_start_subagent_worker",
    "_start_watch_dispatcher",
    "_stop_current_loop",
    "_wire_coordinator_hooks",
    "coordinator_start",
    "coordinator_status_payload",
    "coordinator_stop",
    "get_card_link_consumer",
    "get_chat_consumer",
    "get_coordinator",
    "get_health_aggregator",
    "get_log_exporter",
    "get_scheduler",
    "get_subagent_worker",
    "get_watch_dispatcher",
    "resolve_loop_instructions",
    "run_stuck_chat_sweep",
    "run_watchdog_pass",
    "scheduler_force_progress_current",
    "scheduler_start",
    "scheduler_status",
    "scheduler_stop",
    "scheduler_stop_current",
    "start_browser_heartbeat",
    "start_watchdog",
    "stop_browser_heartbeat",
    "system_start",
    "system_status",
    "system_stop",
]
