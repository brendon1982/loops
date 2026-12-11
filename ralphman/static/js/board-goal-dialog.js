"use strict";

// The goal dialog (goal 58): everything the dialog renders and mutates —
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
//             findGoalCard(id), attachStreams(), refresh(),
//             setRunning(running). Everything else (the event thread,
//             the iteration rail, the Goal-tab blocks, the edit form)
//             is private to this module.
//   boardHelpers — the shared builders board.js passes in:
//             { setMessage, buildEventNode, buildHistoryRow,
//               formatDurationSeconds }. board-helpers.js provides the
//             first two; the history-row builder and the duration
//             formatter stay in board.js (the feature dialog uses them
//             too) and are handed over here.

function createGoalDialogModule(deps) {
  const { api, el, shared, boardHelpers } = deps;
  const { setMessage, buildEventNode, buildHistoryRow,
          formatDurationSeconds } = boardHelpers;

  // Goal columns, in board order (mirrors board.COLUMNS). Used to
  // label the history rows.
  const GOAL_COLUMN_LABELS = {
    backlog: "backlog", todo: "todo", wip: "wip",
    done: "done", failed: "failed",
  };

  // Dialog-local state (goal 58): the event thread (replay/dedupe),
  // the Events tab's iteration rail, the Goal tab's blocks, and the
  // edit form. `selectedGoal` stays shared with board.js and is read
  // through the `shared` accessor. `expandedSeqs` is shared too: the
  // pipeline transcript (board.js) keys its collapsible bubbles by the
  // same seq-keyed Set, so it is handed in via deps.
  const state = {
    // Goal-dialog event state (replay/dedupe, per the old side pane).
    seenSeqs: new Set(),
    expandedSeqs: deps.expandedSeqs,
    lastSeq: 0,
    // Goal-dialog Events tab (goal 43): the full event list (kept so
    // selection changes re-render without a refetch), the goal DB's
    // iterations rows, and the selected iteration (null = "All").
    goalEvents: [],
    goalIterations: [],
    goalIterationSelection: null,
    editingGoal: false,
    goalTab: "goal",
    // Goal-tab state (goal 42): the card the tab was rendered from
    // (body/progress/prompt), the loaded tags/links/comments, and the
    // flag that tags/links/comments have been fetched for the open card.
    goalDetailCard: null,
    goalDetailTags: [],
    goalDetailLinks: [],
    goalDetailComments: [],
    goalDetailLoaded: false,
  };

  // -- goal dialog: events ---------------------------------------------------

  // textNode, isAtBottom, scrollBottom, buildEventNode and the other
  // shared builders live in board-helpers.js (loaded before this file).

  // Append one goal event to the dialog thread, skipping seqs already
  // seen (the SSE channel and the paged replay can overlap). The event
  // always joins the cached list; it is only added to the DOM when it
  // matches the selected iteration, so switching selection re-renders
  // without a refetch.
  function appendEvent(event) {
    if (event.seq !== undefined) {
      if (state.seenSeqs.has(event.seq)) return;
      state.seenSeqs.add(event.seq);
      if (event.seq > state.lastSeq) state.lastSeq = event.seq;
    }
    state.goalEvents.push(event);
    if (!eventMatchesSelection(event)) return;
    const div = buildEventNode(event, state.expandedSeqs);
    if (!div) return;
    const stick = isAtBottom(el.goalEvents);
    el.goalEvents.appendChild(div);
    if (stick) scrollBottom(el.goalEvents);
  }

  // isAtBottom, scrollBottom, buildEventNode, buildEventWrapper,
  // noteText, textNode, buildToolCallBubble and buildCollapsible live in
  // board-helpers.js (loaded before board.js). buildCollapsible takes
  // the expansion Set explicitly: buildCollapsible(event, summary,
  // detail, state.expandedSeqs).

  // Full re-render of the events thread (open goal, reconnect refetch).
  // The full list is kept in state so the iteration rail's selection
  // can re-render from cache; only the selected iteration's rows are
  // in the DOM.
  function renderEvents(events) {
    state.goalEvents = (events || []).slice();
    state.seenSeqs.clear();
    state.lastSeq = 0;
    // Seed the dedupe set with the replayed seqs: the SSE channel and
    // the paged replay can overlap, and a replayed seq must not be
    // appended a second time when it arrives live.
    for (const event of state.goalEvents) {
      if (event.seq === undefined) continue;
      state.seenSeqs.add(event.seq);
      if (event.seq > state.lastSeq) state.lastSeq = event.seq;
    }
    renderFilteredEvents();
  }

  // Re-render the events thread from the cached list, filtered to the
  // selected iteration (null = "All"). Expansion state is seq-keyed
  // (state.expandedSeqs), so it survives the re-render as-is.
  function renderFilteredEvents() {
    el.goalEvents.innerHTML = "";
    for (const event of state.goalEvents) {
      if (!eventMatchesSelection(event)) continue;
      const div = buildEventNode(event, state.expandedSeqs);
      if (div) el.goalEvents.appendChild(div);
    }
    scrollBottom(el.goalEvents);
  }

  function eventMatchesSelection(event) {
    return state.goalIterationSelection === null
      || (event.iteration || 0) === state.goalIterationSelection;
  }

  // -- goal dialog: the iteration rail (goal 43) ------------------------------
  //
  // A slim horizontal list above the events thread: an "All" entry plus
  // one entry per iteration from the goal DB's iterations table
  // (GET /api/board/cards/<id>/iterations). Each entry shows the
  // iteration number, status (NULL while running renders as
  // "running"), duration (finished - started) and step count. Tokens
  // are never rendered (the column is always NULL). Selecting an entry
  // filters the rendered stream client-side; the default selection is
  // the latest iteration (mirroring the Runs view's auto-open).

  function renderIterationRail() {
    clear(el.goalEventsRail);
    const iterations = state.goalIterations;
    if (!iterations.length) {
      el.goalEventsRail.hidden = true;
      return;
    }
    el.goalEventsRail.hidden = false;
    const selection = state.goalIterationSelection;
    const entries = [{ number: null }].concat(iterations);
    for (const entry of entries) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "board-iter-entry";
      button.classList.toggle("selected",
        entry.number === selection);
      button.textContent = entry.number === null
        ? "All" : iterationEntryText(entry);
      button.addEventListener("click", () => {
        selectGoalIteration(entry.number);
      });
      el.goalEventsRail.appendChild(button);
    }
  }

  function iterationEntryText(entry) {
    const status = entry.status || "running";
    const parts = ["iter " + entry.number, status];
    const duration = iterationDuration(entry);
    if (duration !== null) parts.push(formatDurationSeconds(duration));
    parts.push((entry.steps || 0) + " steps");
    return parts.join(" \u00b7 ");
  }

  function iterationDuration(entry) {
    if (entry.started == null || entry.finished == null) return null;
    return Math.max(0, entry.finished - entry.started);
  }

  function selectGoalIteration(number) {
    state.goalIterationSelection = number;
    renderIterationRail();
    renderFilteredEvents();
  }

  // Fetch the goal DB's iterations rows and refresh the rail. The
  // selection is preserved when it still exists; otherwise it falls
  // back to the latest iteration (or "All" when there are none).
  async function loadGoalIterations(cardId) {
    try {
      const data = await api.cardIterations(cardId);
      if (shared.getSelectedGoal() !== cardId) return;
      state.goalIterations = data.iterations || [];
      const numbers = state.goalIterations.map((it) => it.number);
      const previous = state.goalIterationSelection;
      if (previous !== null
          && numbers.indexOf(previous) === -1) {
        state.goalIterationSelection = null;
      }
      if (state.goalIterationSelection === null && numbers.length) {
        // Default selection: the latest iteration (mirrors the Runs
        // view's auto-open).
        state.goalIterationSelection = numbers[numbers.length - 1];
      }
      renderIterationRail();
      if (state.goalIterationSelection !== previous) {
        renderFilteredEvents();
      }
    } catch (err) {
      if (shared.getSelectedGoal() !== cardId) return;
      state.goalIterations = [];
      renderIterationRail();
    }
  }

  // -- goal dialog: history --------------------------------------------------

  // The shared history-row builder lives in board.js (the feature
  // dialog renders the same rows with feature-status labels); it is
  // passed in via boardHelpers.buildHistoryRow.

  function renderHistory(rows) {
    if (!rows || rows.length === 0) {
      clear(el.goalHistory);
      el.goalHistory.appendChild(textNode("board-history-empty",
        "No history yet."));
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
      el.goalHistory.innerHTML = "";
      el.goalHistory.appendChild(textNode("board-history-empty",
        err.message));
    }
  }

  function setGoalTab(tab) {
    state.goalTab = tab === "history" ? "history"
      : (tab === "goal" ? "goal" : "events");
    el.goalTabGoal.classList.toggle("active", state.goalTab === "goal");
    el.goalTabEvents.classList.toggle("active", state.goalTab === "events");
    el.goalTabHistory.classList.toggle("active", state.goalTab === "history");
    el.goalDetail.toggleAttribute("hidden", state.goalTab !== "goal");
    el.goalEventsWrap.toggleAttribute("hidden", state.goalTab !== "events");
    el.goalHistory.toggleAttribute("hidden", state.goalTab !== "history");
    if (state.goalTab === "history" && shared.getSelectedGoal()) {
      loadHistory(shared.getSelectedGoal());
    }
    if (state.goalTab === "goal" && shared.getSelectedGoal()) {
      loadGoalDetailExtras(shared.getSelectedGoal());
    }
  }

  // -- goal dialog: the "Goal" tab (goal 42) ----------------------------------
  //
  // Six blocks, top to bottom: body, latest progress, the system prompt
  // (collapsed), tags, links and comments. Body/progress/prompt render
  // from the card object open() already fetched; tags/links/comments
  // load lazily on first activation of the tab (and are refetched after
  // a tag/comment mutation).

  function renderGoalDetail() {
    const card = state.goalDetailCard;
    if (!card) return;
    renderGoalBody(card);
    renderGoalProgress(card);
    renderGoalPrompt(card);
    renderGoalTags();
    renderGoalLinks();
    renderGoalComments();
  }

  // Block 1: the full goal breakdown, read-only, for every column.
  function renderGoalBody(card) {
    clear(el.goalDetailBody);
    const body = (card.goal && card.goal.body) || "";
    if (!body.trim()) {
      el.goalDetailBody.appendChild(textNode("board-goal-empty",
        "No goal breakdown recorded."));
      return;
    }
    el.goalDetailBody.appendChild(textNode("board-goal-body-text", body));
  }

  // Block 2: the latest progress record (the store keeps one row).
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

  // Block 3: the system prompt, collapsed by default (a <details>).
  function renderGoalPrompt(card) {
    const prompt = (card.goal && card.goal.prompt) || "";
    el.goalDetailPrompt.removeAttribute("open");
    el.goalDetailPromptText.textContent = prompt
      || "No system prompt recorded.";
  }

  // Block 4: tag chips. Backlog cards get inline editing (add via a
  // small input, remove via a per-chip button); other columns are
  // read-only.
  function renderGoalTags() {
    clear(el.goalDetailTags);
    const card = state.goalDetailCard;
    if (!card) return;
    const editable = card.column === "backlog";
    const heading = document.createElement("div");
    heading.className = "board-goal-heading";
    heading.textContent = "Tags";
    el.goalDetailTags.appendChild(heading);
    const row = document.createElement("div");
    row.className = "board-goal-tag-row";
    const tags = state.goalDetailTags || [];
    if (tags.length === 0) {
      row.appendChild(textNode("board-goal-empty", "No tags."));
    }
    for (const tag of tags) {
      const chip = document.createElement("span");
      chip.className = "board-goal-tag-chip";
      chip.appendChild(document.createTextNode(tag));
      if (editable) {
        const remove = document.createElement("button");
        remove.type = "button";
        remove.className = "board-goal-tag-remove";
        remove.textContent = "\u00d7";
        remove.setAttribute("aria-label", "Remove tag " + tag);
        remove.addEventListener("click", () => removeGoalTag(tag));
        chip.appendChild(remove);
      }
      row.appendChild(chip);
    }
    if (editable) {
      const input = document.createElement("input");
      input.type = "text";
      input.className = "board-goal-tag-input";
      input.placeholder = "Add tag";
      const add = () => addGoalTag(input.value);
      input.addEventListener("keydown", (event) => {
        if (event.key === "Enter") {
          event.preventDefault();
          add();
        }
      });
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = "Add";
      button.addEventListener("click", add);
      row.appendChild(input);
      row.appendChild(button);
    }
    el.goalDetailTags.appendChild(row);
  }

  async function addGoalTag(name) {
    const trimmed = String(name || "").trim();
    if (!trimmed || !shared.getSelectedGoal()) return;
    try {
      const result = await api.updateCardTags(shared.getSelectedGoal(), [trimmed]);
      state.goalDetailTags = result.tags || [];
      renderGoalTags();
    } catch (err) {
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
      setMessage(err.message, "error");
    }
  }

  // Block 5: link rows, labelled by kind, opening the linked goal's
  // dialog on click. Read-only (no create/remove UI).
  const LINK_KIND_LABELS = {
    depends_on: "depends on", blocks: "blocks", related_to: "linked to",
  };

  function renderGoalLinks() {
    clear(el.goalDetailLinks);
    const links = state.goalDetailLinks || [];
    if (links.length === 0) return;
    const heading = document.createElement("div");
    heading.className = "board-goal-heading";
    heading.textContent = "Links";
    el.goalDetailLinks.appendChild(heading);
    for (const link of links) {
      const other = link.card;
      const otherId = typeof other === "string" ? other : (other && other.id);
      const otherTitle = typeof other === "string" ? other : (other && other.title);
      const label = LINK_KIND_LABELS[link.kind] || link.kind || "linked to";
      const row = document.createElement("div");
      row.className = "board-goal-link-row";
      row.dataset.linkCardId = otherId || "";
      row.appendChild(textNode("board-goal-link-text",
        label + " \u2192 " + (otherTitle || otherId || "?")));
      if (otherId) {
        row.addEventListener("click", () => open(otherId));
      } else {
        row.classList.add("board-goal-link-dead");
      }
      el.goalDetailLinks.appendChild(row);
    }
  }

  // Block 6: the comment thread (oldest first) plus an add-comment box.
  // Comments are annotations, not edits: allowed in every column.
  function renderGoalComments() {
    clear(el.goalDetailComments);
    const heading = document.createElement("div");
    heading.className = "board-goal-heading";
    heading.textContent = "Comments";
    el.goalDetailComments.appendChild(heading);
    const comments = state.goalDetailComments || [];
    if (comments.length === 0) {
      el.goalDetailComments.appendChild(textNode("board-goal-empty",
        "No comments yet."));
    }
    for (const comment of comments) {
      const row = document.createElement("div");
      row.className = "board-goal-comment";
      const meta = document.createElement("div");
      meta.className = "board-goal-comment-meta";
      meta.textContent = (comment.author || "?") + " \u00b7 "
        + formatDate(comment.created);
      row.appendChild(meta);
      row.appendChild(textNode("board-goal-comment-text", comment.text || ""));
      el.goalDetailComments.appendChild(row);
    }
    const box = document.createElement("div");
    box.className = "board-goal-comment-box";
    const textarea = document.createElement("textarea");
    textarea.rows = 2;
    textarea.placeholder = "Add a comment\u2026";
    const submit = document.createElement("button");
    submit.type = "button";
    submit.textContent = "Add comment";
    submit.addEventListener("click", () => addGoalComment(textarea));
    box.appendChild(textarea);
    box.appendChild(submit);
    el.goalDetailComments.appendChild(box);
  }

  async function addGoalComment(textarea) {
    const text = String(textarea.value || "").trim();
    if (!text || !shared.getSelectedGoal()) return;
    try {
      await api.addCardComment(shared.getSelectedGoal(), text);
      textarea.value = "";
      await loadGoalDetailComments(shared.getSelectedGoal());
    } catch (err) {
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

  async function loadGoalDetailTags(cardId) {
    try {
      const data = await api.cardTags(cardId);
      if (shared.getSelectedGoal() !== cardId) return;
      state.goalDetailTags = data.tags || [];
      renderGoalTags();
    } catch (err) {
      if (shared.getSelectedGoal() !== cardId) return;
      state.goalDetailTags = [];
      renderGoalTags();
    }
  }

  async function loadGoalDetailLinks(cardId) {
    try {
      const data = await api.cardLinks(cardId);
      if (shared.getSelectedGoal() !== cardId) return;
      state.goalDetailLinks = data.links || [];
      renderGoalLinks();
    } catch (err) {
      if (shared.getSelectedGoal() !== cardId) return;
      state.goalDetailLinks = [];
      renderGoalLinks();
    }
  }

  async function loadGoalDetailComments(cardId) {
    try {
      const data = await api.cardComments(cardId);
      if (shared.getSelectedGoal() !== cardId) return;
      state.goalDetailComments = data.comments || [];
      renderGoalComments();
    } catch (err) {
      if (shared.getSelectedGoal() !== cardId) return;
      state.goalDetailComments = [];
      renderGoalComments();
    }
  }

  // -- goal dialog: open/close ------------------------------------------------

  function sync() {
    if (!el.goalDialog) return;
    el.goalDialog.toggleAttribute("hidden", !shared.getSelectedGoal());
    if (!shared.getSelectedGoal()) {
      state.seenSeqs.clear();
      state.expandedSeqs.clear();
      state.lastSeq = 0;
      state.editingGoal = false;
      state.goalDetailCard = null;
      state.goalDetailTags = [];
      state.goalDetailLinks = [];
      state.goalDetailComments = [];
      state.goalDetailLoaded = false;
      el.goalDialogTitle.textContent = "Goal";
      clear(el.goalDetailBody);
      clear(el.goalDetailProgress);
      clear(el.goalDetailTags);
      clear(el.goalDetailLinks);
      clear(el.goalDetailComments);
      el.goalDetailPromptText.textContent = "";
      state.goalEvents = [];
      state.goalIterations = [];
      state.goalIterationSelection = null;
      el.goalEventsRail.hidden = true;
      clear(el.goalEventsRail);
      el.goalEvents.innerHTML = "";
      el.goalHistory.innerHTML = "";
      shared.setRunning(false);
    }
  }

  // Open a goal's dialog: fetch the card (goal text included), replay
  // its events, and attach the `card-<id>` SSE channel. Backlog cards
  // open in edit mode; every other column is read-only.
  async function open(cardId) {
    try {
      const card = await api.getCard(cardId);
      shared.setSelectedGoal(cardId);
      state.editingGoal = card.column === "backlog";
      state.expandedSeqs.clear();
      // Events-tab state (goal 43): the iteration rail loads in
      // parallel with the event replay; the selection defaults to the
      // latest iteration once the rows arrive.
      state.goalEvents = [];
      state.goalIterations = [];
      state.goalIterationSelection = null;
      // Goal-tab state (goal 42): the card feeds body/progress/prompt;
      // tags/links/comments load on first activation of the tab.
      state.goalDetailCard = card;
      state.goalDetailTags = [];
      state.goalDetailLinks = [];
      state.goalDetailComments = [];
      state.goalDetailLoaded = false;
      el.goalDialogTitle.textContent = card.title || "Goal";
      renderGoalEditForm(card);
      renderGoalDetail();
      const data = await api.cardEvents(cardId, 0);
      renderEvents(data.events || []);
      loadGoalIterations(cardId);
      setGoalTab("goal");
      shared.attachStreams();
      sync();
      setMessage("");
    } catch (err) {
      setMessage(err.message, "error");
    }
  }

  function close() {
    shared.setSelectedGoal(null);
    shared.attachStreams();
    sync();
  }

  // -- goal editing ---------------------------------------------------------

  function renderGoalEditForm(card) {
    const editable = card.column === "backlog";
    el.goalEditForm.toggleAttribute("hidden", !state.editingGoal || !editable);
    el.goalEditTitle.value = card.title || "";
    el.goalEditDescription.value = card.description || "";
    // The goal textarea holds the raw goal text (title line + body),
    // exactly as the server stores it; saving sends it back verbatim.
    const goal = card.goal || {};
    const body = goal.body || "";
    el.goalEditGoal.value = body ? (goal.title || card.title || "") + "\n" + body
      : (goal.title || card.title || "");
  }

  async function saveEdit() {
    if (!shared.getSelectedGoal()) return;
    const title = el.goalEditTitle.value.trim();
    if (!title) {
      setMessage("Goal title must not be empty.", "error");
      return;
    }
    try {
      await api.updateCard(shared.getSelectedGoal(), {
        title,
        description: el.goalEditDescription.value,
        goal: el.goalEditGoal.value,
      });
      state.editingGoal = false;
      el.goalDialogTitle.textContent = title;
      setMessage("");
      await shared.refresh();
    } catch (err) {
      setMessage(err.message, "error");
    }
  }

  function toggleEdit() {
    if (!shared.getSelectedGoal()) return;
    const card = shared.findGoalCard(shared.getSelectedGoal());
    if (!card || card.column !== "backlog") return;
    state.editingGoal = !state.editingGoal;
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
  }

  return {
    open, close, sync, wire, setGoalTab, appendEvent, loadGoalIterations,
  };
}