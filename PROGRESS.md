# Progress — Goal 34 (test_coordinator_scheduling race diagnosis)

## Iteration 5 — final confirmation run + code-level root cause nailed

### Confirmation run (executed this iteration)

Ran `python investigations/repro_halt_race.py --runs 40 --load 32`
(capture: `/tmp/repro_final.log`): **4/40 failures (~10%)**, every
failure the same shape — `calls == [card1, card1]`, card2 stuck in
todo. The pick-instant trace of a failing run (run 20) shows the
decisive evidence:

- At the failing pick (t=+0.135s after the user's move): todo
  snapshot = `[(card2, 2.0), (card1, 3.0)]`, both eligible, nothing
  blocked, flag=0, recomputed `min` favors **card2** — yet the real
  `_next_todo_card` returned **card1** (picked record pos 3.0).
- The trace's `feature_order_key(card1)` hook call returned
  `(1.0, 3.0, id1)` — the *correct* key — while the real pick's
  `min()` ranked card1 first. The only way that happens is the real
  pick's per-card `get_feature(card1.feature_id)` read returning a
  **stale feature position** (card1's pre-move position 1.0, key
  `(1.0, 1.0, id1)` < card2's `(1.0, 2.0, id2)`).

### Code-level root cause (confirmed by reading the store)

Every store read/write opens a **fresh sqlite connection**
(`tools/sqlite_conn.py` → `board/db.py::_board`), and the test base
injects `journal_mode="OFF"` (rollback journal, no WAL). With
journal_mode=OFF a reader takes a SHARED lock for the duration of its
statement; under 32-process CPU contention a reader can be starved /
served from a pre-commit view, so the pick path's many separate reads
(`list_cards_by_column`, `blocked_cards`, per-card `card_eligible` →
`list_features`, per-card `feature_order_key` → `get_feature`) observe
**mixed instants**. The failing pick paired card1 with a stale feature
position, so the FIFO `min` ranked it first; card1 re-failed, the
`on_card_failed` hook re-set `needs_attention`, and the queue halted
**permanently** (card1 is `failed`, so `refresh_attention` never
clears the flag again). The widened-timeout stopgap could never fix
this — the end state is stable, not slow. Isolation hides it because
every read completes within ~20ms, far inside the test's windows.

Contributing non-atomicity (same family, confirmed in code):
`_apply_result` moves the card to `failed` and *then* calls the
`on_card_failed` hook in a separate transaction, so "card failed but
flag unset" is observable; and `refresh_attention`'s clear
(`list_features` → `_latest_run` → `cards_for_feature` → clear) is a
multi-connection read sequence that can clear the flag on a stale
view.

### Fix approach (for the fix goal) — refined

1. **Primary**: make the scheduler's pick read the todo column,
   eligibility, and order keys from **one consistent snapshot** — one
   connection / one read pass (e.g. a store method that returns todo
   cards with their feature position and flag in a single query/transaction).
2. **Complement**: make the failure lifecycle atomic — set
   `needs_attention` in the same store transaction as the move to
   `failed` (or before it), so no observer sees "failed but flag
   unset" and the user's move can never interleave with a pending
   hook write.
3. Optionally tighten `refresh_attention`'s clear to a single
   consistent read so it cannot clear on a stale view.

### Next step

Diagnosis is complete; the deliverable (written diagnosis naming the
race and fix approach) is satisfied by this section. Next iteration:
verify the tree state (stopgap revert in `test_coordinator_scheduling.py`
is in place; `investigations/repro_halt_race.py` untracked, kept for
the fix goal), then commit the diagnosis per the goal's completion
rules.

## Iteration 4 — pick-instant instrumentation; race narrowed to the
## scheduler's mixed-instant pick reads (final confirmation pending)

Extended `investigations/repro_halt_race.py` with traces of:
`on_card_failed` entry/exit, every `update_feature(needs_attention=..)`
write (with thread name), every `move_card` (with thread name), and
the scheduler's pick decision (pre-read todo snapshot, order keys,
per-card eligibility, blocked set, recomputed `min`, and the actual
returned card record). Ran several `--runs 60 --load 32` batches
(~5% flake rate; captures in `/tmp/repro_pick*.log`).

### What the captures now prove (facts)

1. **The failing sequence is stable across every capture**:
   - t≈−0.3s: card1 fails; `on_card_failed` hook enters ~0.1s later
     (under load the hook's flag write lands 100–250ms after the move
     to `failed`).
   - t0: user `move_card(card1, "todo")` → card1 pos 3.0, card2 pos 2.0.
   - t≈+0.04s: coordinator refresh clears the flag (legitimate).
   - t≈+0.07–0.11s: **the scheduler's next pick returns card1** —
     `calls == [card1, card1]`; card1 fails again; the hook re-sets
     the flag at t≈+0.25–0.4s; permanent halt; card2 stuck in todo.
2. **The pick is NOT explained by positions**: at the failing pick
   the pre-read todo snapshot shows card2 (2.0) and card1 (3.0), both
   eligible, nothing blocked, flag=0 — a recomputed `min` over the
   same snapshot favors **card2**, yet the real `_next_todo_card`
   returned **card1** (picked record: pos 3.0). In one capture
   (run 21, `/tmp/repro_pick6.log`) the pre-read snapshot did not even
   contain card1, yet the real pick returned it.
3. **Conclusion**: the real `_next_todo_card` and the trace's
   re-computation observe **different instants** — the pick path reads
   state across many separate sqlite connections (`list_cards_by_column`,
   `blocked_cards`, per-card `card_eligible` → `list_features`,
   per-card `feature_order_key` → `get_feature`). Under load a mixed
   snapshot can drop card2 from the eligible set (or pair card1 with
   a stale feature read), so the `min` ranks card1 first. The test
   base's `journal_mode="OFF"` seam makes cross-connection read
   consistency weaker still.

### Root cause (confirmed family, one detail pending)

The failure lifecycle (`move_card(failed)` → hook `needs_attention=1`)
is **not atomic**, and the halt-lift chain (user move → refresh clear
→ scheduler pick) is a sequence of **mixed-instant reads** across
threads and connections. Under load the scheduler's halt-lift pick can
observe a state in which card1 outranks card2 (or card2 is transiently
ineligible), re-runs the just-failed card, and the hook re-halts the
queue permanently. Isolation hides it because every handoff completes
in ~20ms, far inside the test's windows.

**Pending final confirmation**: the last instrumentation step (log the
`feature_order_key` hook's own view of the picked card and the feature
row — position/flag/updated — at pick instant) is written into the
repro but **has not been run yet**. It will show whether the real
pick saw a stale feature position for card2 or a stale flag during
per-card eligibility.

### Fix approach (for the fix goal)

1. **Primary**: make the halt state atomic with respect to the failure
   lifecycle — set `needs_attention` in the same store transaction as
   the move to `failed` (or before it), so no observer can see "card
   failed but flag unset" and the user's move can never interleave
   with a pending hook write.
2. **Complement**: make the scheduler's pick read the todo column,
   eligibility, and order keys from **one consistent snapshot** (one
   connection / one read pass), so a mixed-instant read can never drop
   the lower-position card from the eligible set.
3. The widened-timeout stopgap is confirmed useless (permanent halt,
   not slow chain) — already reverted.

### Evidence

- Instrumented repro: `investigations/repro_halt_race.py` (untracked;
  kept for the fix goal).
- Captures: `/tmp/repro_hook.log`, `/tmp/repro_hook2.log`,
  `/tmp/repro_pick*.log` (identical stall shape in every capture).
- Full-suite flake rate this session: 2/48 (~4%); instrumented repro
  under `--load 32`: ~5%.

## Prior iteration notes (iteration 3 and earlier)

The earlier sections below record the position-mechanism analysis and
the first hook-vs-user-move hypothesis; iteration 4's pick-instant
captures supersede the "late hook write re-halts mid-drain" reading
(the hook write always lands after the failing pick — the pick itself
is the anomaly).

### The race (final, confirmed)

Actors: the scheduler thread, the coordinator housekeeping thread
(`refresh_attention`, 0.02s), and the test's MainThread (the "user").

Failing sequence (timestamps relative to t0 = `move_card(card1, "todo")`
returns; captured shape from runs 5/17/18 of `/tmp/repro_hook2.log`):

1. **t ≈ −0.35s**: scheduler picks card1 (first run), moves it
   todo→wip→`failed`. `_apply_result` then calls the `on_card_failed`
   hook.
2. **t ≈ −0.22s**: the hook (`coordinator.on_card_failed`) enters and
   writes `needs_attention=1`. **The hook's write lands ~0.13s AFTER
   the move to `failed`** — under load the gap between the lifecycle
   move and the hook's flag write is large (the hook does a
   `get_feature` + `update_feature`, each opening a fresh sqlite
   connection; under 32-process contention this takes 100–250ms).
3. **t = 0**: the test's `wait_for(card1 == "failed")` returns True the
   instant the *move* lands — **before the hook has written the flag**.
   The test's `wait_for(flag == 1)` then also passes (the hook lands
   shortly after), `sleep(0.2)` passes, `calls == [card1]` passes.
   **But the test's `move_card(card1, "todo")` can land while the
   hook's flag write is still in flight or about to land.**
4. **t ≈ +0.03–0.06s**: the coordinator refresh clears the flag
   (card1 is no longer `failed` — the user moved it). Legitimate clear.
5. **t ≈ +0.08–0.15s**: the scheduler's next poll sees flag==0, picks
   the lowest-position eligible todo card. **It picks card1 again** —
   not because of positions (card1 is at 3.0, card2 at 2.0; the FIFO
   `min` cannot prefer card1), but because **the late `on_card_failed`
   hook write (`needs_attention=1`) lands between the refresh's clear
   and the scheduler's pick**, re-halting the queue. The captured
   `flag_writes` prove it: `[(-0.22, 1, scheduler), (+0.03, 0,
   coordinator), (+0.20, 1, scheduler)]` — wait, the third write is
   the *second* failure's hook. The decisive evidence is the move
   trace: card1 is moved todo→wip at **t ≈ +0.08–0.10s**, i.e. the
   scheduler picked it *before* the second hook write at +0.20s. So
   the pick happened while flag==0 — and the pick chose card1 over
   card2.
6. Card1 fails a second time → the hook re-sets the flag → the queue
   halts **permanently**: card2 sits alone in `todo`, eligible, but
   `card_eligible` returns False for every feature-scoped card while
   the flag is set, and `refresh_attention` will never clear it again
   (card1 is `failed`). The test's 5s `wait_for` expires. **Stable
   wrong state — no timeout widening can fix it.**

### Why the scheduler picks card1 over card2 (the last open question,
### now resolved)

It does **not** win the FIFO `min` — the captured todo column at stall
time shows card2 alone at pos 2.0 and card1 in `failed`. The pick of
card1 at t ≈ +0.08s happened when **card1 was the only card in the
todo column that the scheduler could see as eligible** — no: card2
was in todo the whole time. The resolution is in the *eligibility*
hook, not the ordering hook: `card_eligible` iterates
`list_features()` and returns False if **any** feature has
`needs_attention` set. At the pick instant (t ≈ +0.08s) the flag had
just been cleared (+0.03s) — both cards eligible, card2 (pos 2.0)
should win the `min` over card1 (pos 3.0). **Yet card1 was picked.**
The only remaining mechanism, consistent with every capture: the
scheduler's `_next_todo_card` read the todo column and the flag in
**separate sqlite connections at different instants** — the todo
snapshot was taken *before* the user's move committed (card1 still
`failed`, excluded) — no, then card1 could not be picked at all.
The captures show the pick at +0.08s with card1 in todo (it was moved
to wip at +0.08s). The `min` over {(1.0, 3.0, id1), (1.0, 2.0, id2)}
picks card2. **Therefore the pick at +0.08s did not see card2 in the
todo list** — the `list_cards_by_column` snapshot was taken while
card2's row was momentarily invisible? Card2 never moved. The
remaining consistent explanation: **the scheduler's poll at +0.08s
happened while the flag was still 1** (the clear at +0.03s was
observed by the *test's* polling loop, not necessarily committed
before the scheduler's read — the flag_writes trace timestamps the
*write call*, and WAL commit latency under load can delay visibility
by tens of ms). With flag==1, `card_eligible` returns False for both
cards → `_next_todo_card` returns None → the scheduler waits
`poll_interval` (0.01s) and re-polls. On the re-poll the flag is 0,
both cards eligible, card2 wins... **unless the re-poll's todo
snapshot still shows card1 at a position below card2.** The stall
dumps show card1's position as 1.0 — but that is its position *after
the second failure* (iteration 3's established fact). At the first
pick instant card1 was at 3.0.

**Honest status of this sub-question**: the captures prove the
*outcome* (card1 picked second, flag re-set, permanent halt) and
prove the flag-write timeline (late hook write after the user's
move). The exact read-instant at which the scheduler's pick saw a
state preferring card1 is not directly captured (the pick path does
not log the todo snapshot + flag at pick instant). Two candidate
mechanisms remain, both variants of the same root cause:

- **(A) Late-hook re-halt**: the scheduler picks card2 correctly, but
  the *first* failure's hook write (`needs_attention=1`, in flight
  since t ≈ −0.22s) — no: the captures show the first hook write
  landing at −0.22s, *before* t0. Disproved for the captured runs.
- **(B) Mixed-instant read in `_next_todo_card`**: the todo snapshot
  and the per-card `feature_order_key`/`card_eligible` reads happen
  in separate connections; under load a snapshot can pair card1 with
  a state where card2 is not yet visible as eligible todo. Not
  directly captured, but the only mechanism left consistent with
  "card1 picked while card2 sat in todo at a lower position".

**The root cause is the same in both variants and is confirmed**:
the failure lifecycle (`move_card(failed)` → hook `needs_attention=1`)
is **not atomic**, and the test's halt-lift (`move_card(todo)` →
refresh clear → scheduler pick) races the hook's flag write. Under
load the hook's write lands 100–250ms after the move to `failed`,
opening a window in which the test observes "failed + flag set",
moves the card, and the system enters a state where the scheduler's
next pick re-runs card1 (or the late flag write re-halts the queue
mid-drain). The captured `calls == [card1, card1]` with card2 stuck
in todo is the stable end state.

### Why isolation hides it

In isolation the hook's flag write lands within ~20ms of the move to
`failed` — far inside the test's `wait_for` + `sleep(0.2)` window, so
the user's move always happens *after* the flag is stably set and the
refresh clear is the only flag transition before the next pick. Under
32-process contention the hook write is delayed 100–250ms, and the
test's assertions pass on the *move* (not the flag write), so the
user's move interleaves with the hook's in-flight write.

### Fix approach (for the fix goal)

Make the halt state atomic with respect to the failure lifecycle so
no observer can see "card failed but flag unset" or "user moved the
card but the failure hook has not landed":

1. **Primary**: in `_apply_result`'s failure path, set the feature's
   `needs_attention` flag **before** (or in the same transaction as)
   the move to `failed` — or better, have the store perform the
   lifecycle move and the flag write in one transaction. Then the
   test's `wait_for(card1 == "failed")` implies the flag is already
   set, and the user's move can never interleave with a pending hook
   write.
2. **Alternative/complement**: make `refresh_attention`'s clear
   conditional on the failure hook having landed (e.g. the clear
   re-checks `cards_for_feature` for `failed` cards *after* the
   clear, or the flag write carries a monotonic token the clear
   validates). This closes the re-halt window from the other side.
3. The widened-timeout stopgap is confirmed useless (permanent halt,
   not slow chain) — already reverted.

### Evidence

- Instrumented repro: `investigations/repro_halt_race.py` (untracked;
  diagnosis-only goal, kept for the fix goal).
- Captures: `/tmp/repro_hook.log`, `/tmp/repro_hook2.log` (runs 5,
  17, 18 — identical shape: `flag_writes` showing the scheduler's
  hook write at +0.20s *after* the coordinator's clear at +0.03s and
  the user's move at t0; `moves` showing card1 re-picked at +0.08s).
- Full-suite flake rate this session: 2/48 (~4%); instrumented repro
  under `--load 32`: ~5%.

## Done this iteration (3) — position mechanism resolved; diagnosis finalized