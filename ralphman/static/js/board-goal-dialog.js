"use strict";

// The goal dialog: everything the dialog renders and mutates —
// the three tabs (Goal / Events / History), the iteration rail, the
// event thread (replay + live SSE rows, deduped by seq), the tags /
// links / comments blocks, and the inline edit form. Extracted from
// board.js so the board module keeps only the board rendering, the
// feature dialog and the system controls.
//
// Plain browser script (no modules): loaded before board.js in
// foot.html / tests/load.js, so its top-level factory declaration is
// visible to board.js in the shared scope.
//
// Closure dependencies are explicit (createGoalDialogModule(deps)):
//   api     — the board API client (same object board.js uses).
//   el      — the goal-dialog entries from board.js's element map.
//   shared  — accessors for the state this module shares with board.js:
//             getSelectedGoal() / setSelectedGoal(id), getSystem(),
//             attachStreams(), refresh(), setRunning(running). The edit
//             form renders from the full card open() cached in
//             state.goalDetailCard, never from the board list card.
//             Everything else (the event thread,
//             the iteration rail, the Goal-tab blocks, the edit form)
//             is private to this module.
//
// The shared builders (setMessage, buildHistoryRow, GOAL_COLUMN_LABELS,
// wireTabs) live in board-helpers.js and the shared log-event renderer
// (buildLogEventNode) in log-renderer.js; the generic helpers
// (createSeqTracker, loadGuarded) live in dom.js, all read as shared
// globals. The duration formatter lives in format.js.

function createGoalDialogModule(deps) {
  const { api, el, shared } = deps;

  // Dialog-local state: the event thread (replay/dedupe),
  // the Events tab's iteration rail, the Goal tab's blocks, and the
  // edit form. `selectedGoal` stays shared with board.js and is read
  // through the `shared` accessor. `expandedSeqs` (the seq-keyed Set
  // the event thread keys its collapsible bubbles with) is owned by
  // board.js and handed in via deps.
  const state = {
    // Goal-dialog event state (replay/dedupe, per the old side pane).
    seqTracker: createSeqTracker(),
    expandedSeqs: deps.expandedSeqs,
    // Goal-dialog Events tab: the full event list (kept so
    // selection changes re-render without a refetch), the goal DB's
    // iterations rows grouped by run, and the selection: a run-group
    // key + iteration number, or null for "All".
    goalEvents: [],
    goalIterations: [],
    goalIterationSelection: null,
    editingGoal: false,
    // Generation token for the edit popover's registration in the
    // shared board registry (board.js): each open takes a fresh token
    // and passes it back on close, so a close that re-enters during a
    // re-registration cannot clobber the newer registration.
    editCloseToken: null,
    goalTab: "goal",
    // Goal-tab state: the card the tab was rendered from
    // (body/progress/prompt), the loaded tags/links/comments, and the
    // flag that tags/links/comments have been fetched for the open card.
    goalDetailCard: null,
    goalDetailTags: [],
    goalDetailLinks: [],
    goalDetailComments: [],
    goalDetailLoaded: false,
  };

  // -- goal dialog: events ---------------------------------------------------

  // The shared renderer's expansion deps: reads and writes the shared
  // per-seq expansion Set (state.expandedSeqs), so a collapsed/expanded
  // bubble survives the full re-renders (reconnect refetch).
  const expandDeps = {
    isExpanded: (seq) => seq !== undefined && seq !== null
      && state.expandedSeqs.has(seq),
    rememberExpanded: (seq) => {
      if (seq !== undefined && seq !== null) state.expandedSeqs.add(seq);
    },
  };

  // One-cell tracker of the last appended node's step key: lets the
  // renderer group consecutive same-step events (spacing rhythm).
  let eventGroupCell = { value: undefined };

  // Append one goal event to the dialog thread, skipping seqs already
  // seen (the SSE channel and the paged replay can overlap). The event
  // always joins the cached list; it is only added to the DOM when it
  // matches the selected iteration, so switching selection re-renders
  // without a refetch.
  function appendEvent(event) {
    if (!state.seqTracker.shouldProcess(event)) return;
    state.goalEvents.push(event);
    if (!eventMatchesSelection(event)) return;
    // The shared one-cell group tracker carries the previous node's
    // step key, so consecutive events of one step join the same
    // log-event-group wrapper (spacing rhythm, runs.css).
    const div = buildLogEventNode(event,
      Object.assign({ group: eventGroupCell }, expandDeps));
    if (!div) return;
    // A builder that returned a non-node on an unexpected payload
    // shape must not throw a DOMException: log and skip this one
    // event so the rest of the thread still renders.
    if (!isNode(div)) {
      logClientError("goal dialog event append", new Error(
        "buildLogEventNode returned a non-Node for kind "
        + String(event && event.kind)));
      return;
    }
    const stick = isAtBottom(el.goalEvents);
    el.goalEvents.appendChild(div);
    if (stick) scrollBottom(el.goalEvents);
  }

  // The shared event renderer (buildLogEventNode, log-renderer.js)
  // takes the board's per-seq expansion Set through this deps object:
  // isExpanded/rememberExpanded read and mutate state.expandedSeqs in
  // place, so expansion survives full re-renders (reconnect refetch).

  // Full re-render of the events thread (open goal, reconnect refetch).
  // The full list is kept in state so the iteration rail's selection
  // can re-render from cache; only the selected run+iteration's rows
  // are in the DOM.
  function renderEvents(events) {
    state.goalEvents = (events || []).slice();
    // Seed the dedupe tracker with the replayed seqs: the SSE channel
    // and the paged replay can overlap, and a replayed seq must not be
    // appended a second time when it arrives live.
    state.seqTracker.reset();
    for (const event of state.goalEvents) {
      state.seqTracker.shouldProcess(event);
    }
    renderFilteredEvents();
  }

  // Re-render the events thread from the cached list, filtered to the
  // selected run group + iteration (null = "All", which shows every
  // run's rows). Expansion state is seq-keyed (state.expandedSeqs),
  // so it survives the re-render as-is.
  function renderFilteredEvents() {
    clear(el.goalEvents);
    eventGroupCell = { value: undefined };
    for (const event of state.goalEvents) {
      if (!eventMatchesSelection(event)) continue;
      // Fresh tracker per render: each new thread restarts grouping.
      const div = buildLogEventNode(event, Object.assign({ group: eventGroupCell },
        expandDeps));
      if (!div) continue;
      // Same guard as appendEvent: skip (and log) a non-Node builder
      // result instead of throwing a DOMException mid-render.
      if (!isNode(div)) {
        logClientError("goal dialog event render", new Error(
          "buildLogEventNode returned a non-Node for kind "
          + String(event && event.kind)));
        continue;
      }
      el.goalEvents.appendChild(div);
    }
    scrollBottom(el.goalEvents);
  }

  function eventMatchesSelection(event) {
    const selection = state.goalIterationSelection;
    if (selection === null) return true;
    return (event.run_id || null) === selection.runKey
      && (event.iteration || 0) === selection.number;
  }

  // -- goal dialog: the iteration rail ---------------------------------------
  //
  // A slim horizontal list above the events thread: an "All" entry plus
  // one composite entry per iteration ("run N · iter M · status …"),
  // grouped by engine run from the goal DB's iterations table
  // (GET /api/board/cards/<id>/iterations returns the rows in run
  // groups: {run_id, first_event, iterations}). The API orders groups
  // oldest first; numbered runs count only real runs in that order.
  // Legacy rows (NULL run_id — pre-identity history) form their own
  // group labeled "earlier runs" instead of borrowing a run number.
  // Each entry also shows status (NULL while running renders as
  // "running"), duration (finished - started) and step count. Tokens
  // are never rendered (the column is always NULL). Selecting an entry
  // filters the rendered stream client-side; the default selection is
  // the latest run's latest iteration (mirroring the Runs view's
  // auto-open).

  // The selection's run-group key: a run_id string, or null for the
  // legacy "earlier runs" group (and for "All", carried by
  // number === null).
  function groupRunKey(group) {
    return group.run_id == null ? null : group.run_id;
  }

  function renderIterationRail() {
    clear(el.goalEventsRail);
    const groups = state.goalIterations;
    if (!groups.length) {
      setHidden(el.goalEventsRail, true);
      return;
    }
    setHidden(el.goalEventsRail, false);
    const selection = state.goalIterationSelection;
    const all = h("button", {
      type: "button",
      class: "board-iter-entry",
      text: "All",
      on: { click: () => selectGoalIteration(null, null) },
    });
    all.classList.toggle("selected", selection === null);
    el.goalEventsRail.appendChild(all);
    for (const { label, group, runKey, iteration } of railEntries(groups)) {
      const button = h("button", {
        type: "button",
        class: "board-iter-entry",
        text: label,
        on: { click: () => selectGoalIteration(runKey, iteration) },
      });
      button.classList.toggle("selected", selection !== null
        && selection.runKey === runKey
        && selection.number === iteration);
      el.goalEventsRail.appendChild(button);
    }
  }

  // Flat rail entries (label, group, run key, iteration) for every
  // iteration row across the groups.
  function railEntries(groups) {
    const entries = [];
    let runNumber = 0;
    for (const group of groups) {
      const runKey = groupRunKey(group);
      // Numbered runs count only real runs (API order, oldest first);
      // the legacy NULL-run_id group keeps runKey null and is labeled
      // separately, never folded into the numbering.
      if (runKey !== null) runNumber += 1;
      const runLabel = runKey === null
        ? "earlier runs" : "run " + runNumber;
      for (const iteration of group.iterations) {
        entries.push({ label: iterationEntryText(runLabel, iteration),
          group, runKey, iteration: iteration.number });
      }
    }
    return entries;
  }

  function iterationEntryText(runLabel, entry) {
    const status = entry.status || "running";
    const parts = [runLabel, "iter " + entry.number, status];
    const duration = iterationDuration(entry);
    if (duration !== null) parts.push(formatDurationSeconds(duration));
    parts.push((entry.steps || 0) + " steps");
    return metaLine(...parts);
  }

  function iterationDuration(entry) {
    if (entry.started == null || entry.finished == null) return null;
    return Math.max(0, entry.finished - entry.started);
  }

  function selectGoalIteration(runKey, number) {
    state.goalIterationSelection =
      number === null ? null : { runKey, number };
    renderIterationRail();
    renderFilteredEvents();
  }

  // Fetch the goal DB's iterations rows (grouped by run) and refresh
  // the rail. The selection is preserved when its (run, iteration)
  // pair still exists; otherwise it falls back to the latest run's
  // latest iteration (or "All" when there are none).
  async function loadGoalIterations(cardId) {
    try {
      const data = await api.cardIterations(cardId);
      if (shared.getSelectedGoal() !== cardId) return;
      state.goalIterations = data.iterations || [];
      const previous = state.goalIterationSelection;
      if (previous !== null && !selectionExists(previous)) {
        state.goalIterationSelection = null;
      }
      if (state.goalIterationSelection === null
          && state.goalIterations.length) {
        // Default selection: the latest run's latest iteration
        // (mirrors the Runs view's auto-open).
        const last = state.goalIterations[state.goalIterations.length - 1];
        const lastIteration = last.iterations[last.iterations.length - 1];
        if (lastIteration) {
          state.goalIterationSelection =
            { runKey: groupRunKey(last), number: lastIteration.number };
        }
      }
      renderIterationRail();
      if (state.goalIterationSelection !== previous) {
        renderFilteredEvents();
      }
    } catch (err) {
      logClientError("goal dialog iterations load", err);
      if (shared.getSelectedGoal() !== cardId) return;
      state.goalIterations = [];
      renderIterationRail();
    }
  }

  function selectionExists(selection) {
    for (const group of state.goalIterations) {
      if (groupRunKey(group) !== selection.runKey) continue;
      if (group.iterations.some((it) => it.number === selection.number)) {
        return true;
      }
    }
    return false;
  }

  // -- goal dialog: history --------------------------------------------------

  // The shared history-row builder lives in board-helpers.js (the
  // feature dialog renders the same rows with feature-status labels).

  function renderHistory(rows) {
    if (!rows || rows.length === 0) {
      renderEmpty(el.goalHistory, "board-history-empty", "No history yet.");
      return;
    }
    renderList(el.goalHistory, rows, (row) => row.id,
      (row) => buildHistoryRow(row, GOAL_COLUMN_LABELS));
  }

  async function loadHistory(cardId) {
    try {
      const data = await api.cardHistory(cardId);
      renderHistory(data.history || []);
    } catch (err) {
      logClientError("goal dialog history load", err);
      renderEmpty(el.goalHistory, "board-history-empty", err.message);
    }
  }

  // The tab switcher: wireTabs toggles the buttons and
  // panels; the side effects (history load / detail extras load) run
  // in onSelect.
  const applyGoalTab = wireTabs({
    tabs: {
      goal: { button: el.goalTabGoal, panel: el.goalDetail },
      events: { button: el.goalTabEvents, panel: el.goalEventsWrap },
      history: { button: el.goalTabHistory, panel: el.goalHistory },
    },
    onSelect: (tab) => {
      state.goalTab = tab;
      if (tab === "history" && shared.getSelectedGoal()) {
        loadHistory(shared.getSelectedGoal());
      }
      if (tab === "goal" && shared.getSelectedGoal()) {
        loadGoalDetailExtras(shared.getSelectedGoal());
      }
    },
  });

  function setGoalTab(tab) {
    applyGoalTab(tab === "history" ? "history"
      : (tab === "goal" ? "goal" : "events"));
  }

  // -- goal dialog: the "Goal" tab -------------------------------------------
  //
  // Blocks, top to bottom: title, description, goal text (body),
  // latest progress, tags, links and comments. Title/description/
  // body/progress render from the card object open() already fetched;
  // tags/links/comments load lazily on first activation of the tab
  // (and are refetched after a tag/comment mutation).

  function renderGoalDetail() {
    const card = state.goalDetailCard;
    if (!card) return;
    renderGoalTitle(card);
    renderGoalDescription(card);
    renderGoalBody(card);
    renderGoalProgress(card);
    renderGoalTags();
    renderGoalLinks();
    renderGoalComments();
  }

  // Block 1: the card title, read-only. The dialog header
  // shows it too, but the labelled block keeps the three card fields
  // unambiguous.
  function renderGoalTitle(card) {
    clear(el.goalDetailTitle);
    el.goalDetailTitle.appendChild(h("div", {
      class: "board-goal-heading",
      text: "Title",
    }));
    el.goalDetailTitle.appendChild(textNode("board-goal-title-text",
      card.title || ""));
  }

  // Block 2: the card description, read-only.
  function renderGoalDescription(card) {
    clear(el.goalDetailDescription);
    el.goalDetailDescription.appendChild(h("div", {
      class: "board-goal-heading",
      text: "Description",
    }));
    const description = card.description || "";
    if (!description.trim()) {
      el.goalDetailDescription.appendChild(textNode("board-goal-empty",
        "No description."));
      return;
    }
    el.goalDetailDescription.appendChild(
      textNode("board-goal-description-text", description));
  }

  // Block 3: the full goal breakdown, read-only, for every column.
  function renderGoalBody(card) {
    clear(el.goalDetailBody);
    el.goalDetailBody.appendChild(h("div", {
      class: "board-goal-heading",
      text: "Goal text",
    }));
    const body = (card.goal && card.goal.body) || "";
    if (!body.trim()) {
      renderEmpty(el.goalDetailBody, "board-goal-empty",
        "No goal breakdown recorded.");
      return;
    }
    el.goalDetailBody.appendChild(textNode("board-goal-body-text", body));
  }

  // Block 4: the latest progress record (the store keeps one row).
  function renderGoalProgress(card) {
    clear(el.goalDetailProgress);
    const progress = card.progress || {};
    const heading = document.createElement("div");
    heading.className = "board-goal-heading";
    heading.textContent = "Latest progress";
    el.goalDetailProgress.appendChild(heading);
    if (!progress.text || !progress.text.trim()) {
      el.goalDetailProgress.appendChild(textNode("board-goal-empty",
        "No progress recorded yet."));
      return;
    }
    el.goalDetailProgress.appendChild(
      textNode("board-goal-progress-text", progress.text));
    if (progress.updated) {
      el.goalDetailProgress.appendChild(textNode("board-goal-progress-updated",
        "Updated " + formatDate(progress.updated)));
    }
  }

  // Block 5: tag chips. Backlog cards get inline editing (add via a
  // small input, remove via a per-chip button); other columns are
  // read-only.
  function renderGoalTags() {
    clear(el.goalDetailTags);
    const card = state.goalDetailCard;
    if (!card) return;
    const editable = card.column === "backlog";
    el.goalDetailTags.appendChild(h("div", {
      class: "board-goal-heading",
      text: "Tags",
    }));
    const tags = state.goalDetailTags || [];
    const chips = [];
    if (tags.length === 0) {
      chips.push(textNode("board-goal-empty", "No tags."));
    }
    for (const tag of tags) {
      chips.push(h("span", { class: "board-goal-tag-chip" }, tag,
        editable ? h("button", {
          type: "button",
          class: "board-goal-tag-remove",
          text: "\u00d7",
          "aria-label": "Remove tag " + tag,
          on: { click: () => removeGoalTag(tag) },
        }) : null));
    }
    if (editable) {
      const input = h("input", {
        type: "text",
        class: "board-goal-tag-input",
        placeholder: "Add tag",
      });
      const add = () => addGoalTag(input.value);
      input.addEventListener("keydown", (event) => {
        if (event.key === "Enter") {
          event.preventDefault();
          add();
        }
      });
      chips.push(input);
      // The Add control is an icon-only plus (the same glyph and the
      // shared icon-only square as the comment box's submit button).
      // Icon-only buttons carry title + aria-label; the svg is
      // aria-hidden per the icons.js convention.
      const addBtn = h("button", {
        type: "button",
        class: "board-goal-tag-add icon-only",
        title: "Add this tag",
        html: icon("plus", { size: "sm" }),
        on: { click: add },
      });
      addBtn.setAttribute("aria-label", "Add this tag");
      chips.push(addBtn);
    }
    el.goalDetailTags.appendChild(h("div", { class: "board-goal-tag-row" },
      ...chips));
  }

  async function addGoalTag(name) {
    const trimmed = String(name || "").trim();
    if (!trimmed || !shared.getSelectedGoal()) return;
    try {
      const result = await api.updateCardTags(shared.getSelectedGoal(), [trimmed]);
      state.goalDetailTags = result.tags || [];
      renderGoalTags();
    } catch (err) {
      logClientError("goal dialog add tag", err);
      setMessage(err.message, "error");
    }
  }

  async function removeGoalTag(name) {
    if (!shared.getSelectedGoal()) return;
    try {
      const result = await api.updateCardTags(shared.getSelectedGoal(), null, [name]);
      state.goalDetailTags = result.tags || [];
      renderGoalTags();
    } catch (err) {
      logClientError("goal dialog remove tag", err);
      setMessage(err.message, "error");
    }
  }

  // Block 6: link rows, labelled by kind, opening the linked goal's
  // dialog on click. Read-only (no create/remove UI).
  //
  // Direction matters: the store returns every link touching this card
  // (outbound AND inbound) with a `direction` field, but the kind label
  // only reads correctly for outbound rows. "A depends on B" stored as
  // an outbound link reads as "depends on B" here; the same row seen
  // from B's card (direction "in") must flip to "depended on by A", or
  // the reader concludes the dependent card depends on its own
  // dependencies. related_to is symmetric and needs no flip.
  const LINK_KIND_LABELS = {
    depends_on: "depends on", blocks: "blocks", related_to: "linked to",
  };
  const LINK_INBOUND_LABELS = {
    depends_on: "\u2190 depended on by", blocks: "\u2190 blocked by",
    related_to: "\u2194 linked to",
  };

  function linkRowText(link, otherTitle) {
    const name = otherTitle || "?";
    if (link.direction === "in" && link.kind !== "related_to") {
      const label = LINK_INBOUND_LABELS[link.kind]
        || (LINK_KIND_LABELS[link.kind] || link.kind || "linked to")
          + " (inbound)";
      return label + " " + name;
    }
    const label = LINK_KIND_LABELS[link.kind] || link.kind || "linked to";
    return label + " \u2192 " + name;
  }

  function renderGoalLinks() {
    clear(el.goalDetailLinks);
    const links = state.goalDetailLinks || [];
    if (links.length === 0) return;
    el.goalDetailLinks.appendChild(h("div", {
      class: "board-goal-heading",
      text: "Links",
    }));
    for (const link of links) {
      const other = link.card;
      const otherId = typeof other === "string" ? other : (other && other.id);
      const otherTitle = typeof other === "string" ? other : (other && other.title);
      el.goalDetailLinks.appendChild(h("div", {
        class: "board-goal-link-row" + (otherId ? "" : " board-goal-link-dead"),
        dataset: { linkCardId: otherId || "" },
        on: otherId ? { click: () => open(otherId) } : null,
      }, textNode("board-goal-link-text",
        linkRowText(link, otherTitle))));
    }
  }

  // Block 7: the comment thread (oldest first) plus an add-comment box.
  // Comments are annotations, not edits: allowed in every column.
  function renderGoalComments() {
    clear(el.goalDetailComments);
    el.goalDetailComments.appendChild(h("div", {
      class: "board-goal-heading",
      text: "Comments",
    }));
    const comments = state.goalDetailComments || [];
    if (comments.length === 0) {
      el.goalDetailComments.appendChild(textNode("board-goal-empty",
        "No comments yet."));
    }
    // The "send to loop" checkbox is editable only while the goal is
    // in wip: it steers the loop that is (or will be) running on it.
    const editable = !!(state.goalDetailCard
      && state.goalDetailCard.column === "wip");
    for (const comment of comments) {
      el.goalDetailComments.appendChild(h("div", { class: "board-goal-comment" },
        h("div", {
          class: "board-goal-comment-meta",
          text: metaLine(comment.author || "?",
            formatDate(comment.created)),
        }),
        textNode("board-goal-comment-text", comment.text || ""),
        h("label", { class: "board-goal-comment-send" },
          h("input", {
            type: "checkbox",
            checked: comment.send_to_loop !== 0,
            disabled: !editable,
            on: { change: (event) => toggleGoalCommentSend(
              comment, event.target.checked) },
          }),
          "send to loop")));
    }
    const textarea = h("textarea", {
      rows: 2,
      placeholder: "Add a comment\u2026",
    });
    // Submit button: a small icon-only plus, absolutely positioned
    // over the textarea's right edge (the chat composer's attach
    // button pattern). Icon-only buttons are aria-hidden on the svg
    // and carry title + aria-label for the accessible name.
    const submit = h("button", {
      type: "button",
      class: "board-goal-comment-submit icon-only",
      title: "Add comment",
      html: icon("plus", { size: "sm" }),
      on: { click: () => addGoalComment(textarea) },
    });
    // h() sets unknown keys as properties, but the fake DOM stores
    // attributes via attributes[name]; set the accessible name the
    // attribute way so both DOMs agree.
    submit.setAttribute("aria-label", "Add comment");
    const box = h("div", { class: "board-goal-comment-box" },
      textarea, submit);
    el.goalDetailComments.appendChild(box);
  }

  async function toggleGoalCommentSend(comment, send) {
    const cardId = shared.getSelectedGoal();
    if (!cardId) return;
    try {
      await api.setCardCommentSendToLoop(cardId, comment.id, send);
      await loadGoalDetailComments(cardId);
    } catch (err) {
      logClientError("goal dialog toggle send-to-loop", err);
      setMessage(err.message, "error");
      await loadGoalDetailComments(cardId);
    }
  }

  async function addGoalComment(textarea) {
    const text = String(textarea.value || "").trim();
    if (!text || !shared.getSelectedGoal()) return;
    try {
      await api.addCardComment(shared.getSelectedGoal(), text);
      textarea.value = "";
      await loadGoalDetailComments(shared.getSelectedGoal());
    } catch (err) {
      logClientError("goal dialog add comment", err);
      setMessage(err.message, "error");
    }
  }

  // Lazy load of the tags/links/comments blocks on first activation of
  // the Goal tab (and after mutations, which call the loaders directly).
  async function loadGoalDetailExtras(cardId) {
    if (state.goalDetailLoaded && state.goalDetailCard
        && state.goalDetailCard.id === cardId) {
      return;
    }
    state.goalDetailLoaded = true;
    await Promise.all([
      loadGoalDetailTags(cardId),
      loadGoalDetailLinks(cardId),
      loadGoalDetailComments(cardId),
    ]);
  }

  // The three loaders share one shape (fetch → stale-check against
  // the selection → set state → render, with the same fallback on
  // failure), so they go through loadGuarded (dom.js).
  async function loadGoalDetailTags(cardId) {
    await loadGuarded(
      () => api.cardTags(cardId),
      (data) => {
        state.goalDetailTags = (data && data.tags) || [];
        renderGoalTags();
      },
      () => shared.getSelectedGoal() !== cardId);
  }

  async function loadGoalDetailLinks(cardId) {
    await loadGuarded(
      () => api.cardLinks(cardId),
      (data) => {
        state.goalDetailLinks = (data && data.links) || [];
        renderGoalLinks();
      },
      () => shared.getSelectedGoal() !== cardId);
  }

  async function loadGoalDetailComments(cardId) {
    await loadGuarded(
      () => api.cardComments(cardId),
      (data) => {
        state.goalDetailComments = (data && data.comments) || [];
        renderGoalComments();
      },
      () => shared.getSelectedGoal() !== cardId);
  }

  // The popover registry key this dialog's edit form registers under
  // (board.js owns the registry; the key is shared by both dialogs'
  // edit forms — only one dialog is open at a time).
  const EDIT_POPOVER_KEY = "edit";

  // The Edit button's resting accessible name (the partial seeds it;
  // renderGoalEditButton flips it to "Cancel editing this goal" while
  // the form is open). The button is icon-only, so the title/aria-label
  // pair IS its label.
  const EDIT_LABEL = "Edit this goal";

  // -- goal dialog: open/close ------------------------------------------------

  function sync() {
    if (!el.goalDialog) return;
    setHidden(el.goalDialog, !shared.getSelectedGoal());
    if (!shared.getSelectedGoal()) {
      state.seqTracker.reset();
      state.expandedSeqs.clear();
      state.editingGoal = false;
      state.goalDetailCard = null;
      state.goalDetailTags = [];
      state.goalDetailLinks = [];
      state.goalDetailComments = [];
      state.goalDetailLoaded = false;
      el.goalDialogTitle.textContent = "Goal";
      // The Edit button's label belongs to the editing state: reset
      // it with the flag so a reopened dialog never keeps "Cancel".
      el.btnGoalEdit.title = EDIT_LABEL;
      el.btnGoalEdit.setAttribute("aria-label", EDIT_LABEL);
      clear(el.goalDetailTitle);
      clear(el.goalDetailDescription);
      clear(el.goalDetailBody);
      clear(el.goalDetailProgress);
      clear(el.goalDetailTags);
      clear(el.goalDetailLinks);
      clear(el.goalDetailComments);
      // The Edit button is hidden again until a backlog card
      // is opened (renderGoalEditButton owns its visibility/label).
      setHidden(el.btnGoalEdit, true);
      state.goalEvents = [];
      state.goalIterations = [];
      state.goalIterationSelection = null;
      setHidden(el.goalEventsRail, true);
      clear(el.goalEventsRail);
      clear(el.goalEvents);
      clear(el.goalHistory);
      shared.setRunning(false);
    }
  }

  // Open a goal's dialog: fetch the card (goal text included), replay
  // its events, and attach the `card-<id>` SSE channel. Every goal
  // opens read-only: editing is an explicit action via the
  // Edit button, which only backlog cards get (the server refuses
  // edits to other columns with 409).
  async function open(cardId) {
    try {
      const card = await api.getCard(cardId);
      shared.setSelectedGoal(cardId);
      // Always open read-only, whatever the column.
      state.editingGoal = false;
      state.expandedSeqs.clear();
      // Events-tab state: the iteration rail loads in
      // parallel with the event replay; the selection defaults to the
      // latest iteration once the rows arrive.
      state.goalEvents = [];
      state.goalIterations = [];
      state.goalIterationSelection = null;
      // Goal-tab state: the card feeds body/progress/prompt;
      // tags/links/comments load on first activation of the tab.
      state.goalDetailCard = card;
      state.goalDetailTags = [];
      state.goalDetailLinks = [];
      state.goalDetailComments = [];
      state.goalDetailLoaded = false;
      el.goalDialogTitle.textContent = card.title || "Goal";
      renderGoalEditForm(card);
      renderGoalDetail();
      // Page through the whole event history: the server caps each
      // page, so a single fetch would silently drop every event past
      // the first page. The seq tracker dedupes any overlap with the
      // live SSE channel.
      const events = await api.fetchAllEvents(
        (afterSeq) => api.cardEvents(cardId, afterSeq));
      renderEvents(events);
      loadGoalIterations(cardId);
      setGoalTab("goal");
      shared.attachStreams();
      sync();
      setMessage("");
    } catch (err) {
      logClientError("goal dialog render", err);
      setMessage(err.message, "error");
    }
  }

  function close() {
    // The ask-agent menu belongs to the dialog's lifecycle: whenever
    // the dialog hides (Close button, backdrop click, selection lost),
    // its popover closes too — a reopened dialog must show a closed
    // menu with a fresh question textarea, not a surviving popover.
    if (deps.actionMenu) deps.actionMenu.close();
    // Same for an open edit form: reset the editing state without the
    // re-render dance (the dialog is about to hide anyway) and drop
    // the popover registry's close entry so a stale one can never
    // reach this dialog's closed form.
    state.editingGoal = false;
    if (deps.onEditClosed) deps.onEditClosed(EDIT_POPOVER_KEY, state.editCloseToken);
    shared.setSelectedGoal(null);
    shared.attachStreams();
    sync();
  }

  // -- goal editing ---------------------------------------------------------

  function renderGoalEditForm(card) {
    const editable = card.column === "backlog";
    const open = state.editingGoal && editable;
    setHidden(el.goalEditForm, !open);
    // One popover at a time: when the form is open, close any other
    // board popover (an ask-agent menu in any dialog) via the shared
    // registry's close-others callback, and register this form's close
    // entry so the ask-agent menu can close it (board.js wires both;
    // the shared edit key means re-registering replaces the other
    // dialog's entry — only one dialog is open at a time).
    if (open && deps.onEditOpened) {
      const token = {};
      state.editCloseToken = token;
      deps.onEditOpened(EDIT_POPOVER_KEY, () => closeEditPopover(token));
    }
    // The form is a floating popover: anchor it directly against the
    // Edit button while it is open (the helper falls back to the CSS
    // anchor when no layout engine is available).
    if (open) {
      anchorEditFormToHeader(el.goalDialog, el.btnGoalEdit,
        el.goalEditForm);
    }
    el.goalEditTitle.value = card.title || "";
    el.goalEditDescription.value = card.description || "";
    // One field per DB column: the textarea holds only the
    // goal body; the title lives in the Title input. Saving sends the
    // body alone and the server stores it as the goal row's body.
    const goal = card.goal || {};
    el.goalEditGoal.value = goal.body || "";
    renderGoalEditButton(card);
  }

  // The Edit button: icon-only (pencil, painted by board.js) and
  // visible only for backlog cards (the server refuses edits to other
  // columns with 409). While the form is open the tooltip and
  // accessible name flip to "Cancel" so the toggle is
  // self-explanatory.
  function renderGoalEditButton(card) {
    const editable = card.column === "backlog";
    setHidden(el.btnGoalEdit, !editable);
    const label = state.editingGoal
      ? "Cancel editing this goal" : EDIT_LABEL;
    el.btnGoalEdit.title = label;
    el.btnGoalEdit.setAttribute("aria-label", label);
  }

  async function saveEdit() {
    if (!shared.getSelectedGoal()) return;
    const title = el.goalEditTitle.value.trim();
    if (!title) {
      setMessage("Goal title must not be empty.", "error");
      return;
    }
    try {
      // The form closes after a successful save and the
      // read-only view refreshes from the updated card. The server
      // returns the updated card (title/description/goal included):
      // cache it and re-render both the form (which hides itself when
      // editingGoal is false) and the read-only blocks, so the dialog
      // never shows stale values.
      const updated = await api.updateCard(shared.getSelectedGoal(), {
        title,
        description: el.goalEditDescription.value,
        goal: el.goalEditGoal.value,
      });
      state.editingGoal = false;
      state.goalDetailCard = updated;
      el.goalDialogTitle.textContent = title;
      renderGoalEditForm(updated);
      renderGoalDetail();
      setMessage("");
      await shared.refresh();
    } catch (err) {
      logClientError("goal dialog save edit", err);
      setMessage(err.message, "error");
    }
  }

  function toggleEdit() {
    if (!shared.getSelectedGoal()) return;
    // Render from the full card open() fetched (title, description,
    // goal), not the board list card (title/description only): the
    // list card has no goal text, so re-opening the form from it
    // would silently drop the body.
    const card = state.goalDetailCard;
    if (!card || card.column !== "backlog") return;
    state.editingGoal = !state.editingGoal;
    // renderGoalEditForm repopulates the fields from the cached card,
    // so cancelling discards unsaved changes.
    renderGoalEditForm(card);
  }

  // The dialog's own buttons (close / edit / save). The Stop button
  // stays in board.js: stopping the loop is a board-level action.
  function wire() {
    el.btnGoalClose.addEventListener("click", close);
    el.btnGoalEdit.addEventListener("click", toggleEdit);
    el.btnSaveGoal.addEventListener("click", saveEdit);
    el.goalTabGoal.addEventListener("click", () => setGoalTab("goal"));
    el.goalTabEvents.addEventListener("click", () => setGoalTab("events"));
    el.goalTabHistory.addEventListener("click", () => setGoalTab("history"));
    // The ask-agent action menu: board.js owns its instance and the
    // navigation callback; the dialog only wires the trigger button.
    if (deps.actionMenu) deps.actionMenu.wire();
  }

  // Close the edit popover from the outside: the shared popover
  // registry's close entry (board.js) calls this when another board
  // popover opens, so only one popover is open at a time. It is a no-op
  // while the form is closed (the label reset in sync() owns the
  // closed state).
  function closeEditPopover(token) {
    if (!state.editingGoal) return;
    // Stale-generation guard: the registry's re-registration closes
    // the PREVIOUS close entry while the NEW registration (with a
    // fresh token) is already in flight. A close carrying a token
    // older than the current one must not touch the editing state —
    // the fresh registration owns it from here on.
    if (token && token !== state.editCloseToken) return;
    state.editingGoal = false;
    // Drop the popover registry's close entry: this form just closed
    // through its own close entry (or an ask-agent open), so the
    // registry must not carry a stale one. The token guards the
    // generation: when this close runs re-entrantly inside a
    // re-registration (board.js's registry closes the previous entry
    // while installing the new one), the newer registration's token
    // already replaced this one's, so the stale call is ignored and
    // the fresh handle survives.
    if (deps.onEditClosed) {
      deps.onEditClosed(EDIT_POPOVER_KEY, token || state.editCloseToken);
    }
    const card = state.goalDetailCard;
    if (card) renderGoalEditForm(card);
  }

  return {
    open, close, sync, wire, setGoalTab, appendEvent, loadGoalIterations,
    closeEditPopover,
  };
}