# Goal 91 — Durable queue contract: one shared model, enforced in the test run

## Context

Goal 85 (landed, `7fb8129`) gave the durable queue message parity (the
event type is now persisted with the row) and an explicit ack contract.
What it did **not** do is write the *message contract* down in one
place. Today the shape of an events-log payload lives in two private
assumptions:

- **Producers** (`board_api/_common.py`, `scheduler_publish.py`,
  `events_log/store.py::publish_transition`) each build a payload dict
  by hand.
- **Consumers** (`watch_dispatcher/core.py`, `chat_consumer.py`,
  `pipeline_consumer.py`) each decode the payload and guess at its
  shape (`payload.get("type")`, `payload["card"]`, ...).

Nothing forces the two sides to agree. That is exactly how the
board-channel bug (goal 82) happened: the producer published
`{"card": ...}` with no `type`, the consumer looked for
`payload["type"]`, and the mismatch was a silent no-op. Python has no
runtime type enforcement, but it *can* express the contract and
*can* enforce it in the test run — this goal does both.

## What to do

### 1. One shared contract module

Create `ralphman/events_log/contract.py` (or extend the package) that
defines the event shape **once**, as the single source of truth both
sides import:

- A `TypedDict` (or frozen dataclass + `to_dict`/`from_dict`) per event
  kind that crosses the queue: at minimum the board-channel card and
  feature events, the goal/feature transition topics, and the
  chat-classify / feature-reviewable topics. Each carries the fields
  consumers actually read (`type`, `card`/`feature`, `data`, ...).
- Helper constructors for producers (`make_card_moved(card) -> ...`)
  and a validator/decoder for consumers (`decode_event(row) -> ...`
  that raises on a shape mismatch rather than returning a partial
  dict).
- The module docstring states the contract in prose: what every event
  must carry, and that consumers must decode through the helper.

### 2. Couple producers and consumers to it

- Producers build payloads through the contract's constructors instead
  of hand-rolled dicts.
- Consumers decode through the contract's validator instead of
  `payload.get(...)` guessing. A mismatch raises — which the goal 85
  ack contract already turns into a `failed` outcome (retry, then
  dead-letter), so a shape violation is now loud, not silent.
- Keep the change behavior-preserving: the same events go on the wire;
  only the construction/decoding path changes.

### 3. Enforce it in the test run

Two complementary enforcement layers, both running as part of the
existing suite:

- **(a) Shape tests** — a `test_events_contract.py` that, for every
  event kind, publishes a representative event through the real
  producer path and asserts the consumer-side decoder accepts it and
  reads the expected fields. This is the cheapest enforcement and
  would have caught the goal 82 bug on day one. Add a negative case:
  a malformed payload (missing `type`, wrong shape) is rejected by the
  decoder.
- **(b) Static typing check** — add `mypy` to `requirements.txt` and a
  guardrail test (following the `tests/test_file_size_guardrail.py`
  pattern) that runs mypy over the contract module and its coupled
  producers/consumers, failing the suite on a type error. If mypy is
  too heavy for the whole repo, scope it to `events_log/contract.py`
  and the files that import it. Document the scope chosen.

The guardrail test must **hard-fail when mypy is not installed** —
this is NOT a graceful-skip case. The repo already depends on
third-party packages via `requirements.txt` (e.g. tree-sitter), so a
checkout without `pip install -r requirements.txt` is already
unsupported; a missing mypy is the same class of misconfiguration and
must be surfaced, not silently skipped. The failure message must name
the fix (`pip install -r requirements.txt`). Unlike the js suite (node
is an optional external tool), mypy is a declared project dependency,
so its absence is a setup error, not an environmental limitation.

## Constraints

- Behavior-preserving: no change to what events are published or how
  consumers act on them — only the construction/decoding path.
- Do not change the in-memory bus message shape (SSE clients depend on
  it).
- Do not weaken or delete existing tests; goal 85's ack-contract tests
  must keep passing.
- Keep touched files under the 500-line limit (AGENTS.md); extract a
  cohesive module if the contract pushes a file over.
- Follow the failure-logging discipline (goal 77): a decoder rejection
  logs with the identifying ids before raising.

## Done when

- One module defines the queue's message contract; producers and
  consumers both import it; no side hand-rolls the payload shape.
- Shape tests pass for every event kind, including a negative case.
- The mypy guardrail test runs in the suite and hard-fails when mypy
  is absent (naming `pip install -r requirements.txt` as the fix) or
  when a contract violation is found.
- Full suite green. Commit with a concise message naming both
  enforcement layers.
