"use strict";

// The goal dialog's Goal tab and History tab: the history rows, the
// title/description/body/progress blocks, and the tags / links /
// comments blocks with their lazy loaders. Extracted from
// board-goal-dialog.js so the dialog shell keeps the open/close
// lifecycle, the tab switcher and the wiring.
//
// Plain browser script (no modules): loaded after board-goal-events.js
// in foot.html / tests/load.js, so its top-level factory declaration is
// visible to board-goal-dialog.js in the shared scope.
//
// Closure dependencies are explicit (createGoalDetailModule(deps)):
//   api     — the board API client (same object board.js uses).
//   el      — the goal-dialog entries from board.js's element map.
//   shared  — accessors for the state shared with board.js (at least
//             getSelectedGoal()); the same bundle the dialog shell gets.
//   state   — the dialog's shared state object, owned by the shell:
//             goalDetailCard / goalDetailTags / goalDetailLinks /
//             goalDetailComments / goalDetailLoaded live here so the
//             shell can reset them on close.
//
// The shared builders (buildHistoryRow, GOAL_COLUMN_LABELS, wireTabs)
// live in board-helpers.js and the generic helpers (loadGuarded) in
// dom.js, all read as shared globals. setDialogMessage comes from
// board-helpers.js; the duration/date formatters from format.js.

function createGoalDetailModule(deps) {
  const { api, el, shared, state } = deps;

  // This dialog's own status line. The board-wide #board-message sits
  // under the board panel, which the dialog's fixed overlay covers, so
  // errors caught here go to the toast plus this line instead (the same
  // pattern as board-goal-dialog.js's dialogMessage).
  const dialogMessage = (text, severity) =>
    setDialogMessage("goal-message", text, severity);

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
        class: "board-goal-tag-input input-field",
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
      toast(err.message, "error");
      dialogMessage(err.message, "error");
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
      toast(err.message, "error");
      dialogMessage(err.message, "error");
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
    depends_on: "depends on", related_to: "linked to",
  };
  const LINK_INBOUND_LABELS = {
    depends_on: "\u2190 depended on by",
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
        on: otherId ? { click: () => shared.openGoal(otherId) } : null,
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
      class: "input-field",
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
      toast(err.message, "error");
      dialogMessage(err.message, "error");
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
      toast(err.message, "error");
      dialogMessage(err.message, "error");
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

  return {
    loadHistory, renderGoalDetail, loadGoalDetailExtras,
    renderGoalTags, renderGoalLinks, renderGoalComments,
  };
}
