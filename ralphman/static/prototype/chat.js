/* Prototype chat view — the full chat screen, mocked.

   Prototype-scoped script: it only touches elements inside the
   prototype shell (ids prefixed `prototype-`). There are no API calls
   and no SSE. The screen mirrors the live two-panel chat view
   (static/partials/view-chat.html): a chats-list panel beside the chat
   panel, with a "Select a chat" empty state until one is selected.
   The catalogue, the per-chat threads, selection, New Chat and Delete
   are all in-memory mock data. Feature coverage otherwise matches the
   live view: Markdown rendering (marked + DOMPurify via the shared
   markdown.js), collapsible tool-call bubbles (daisyUI collapse), a
   simulated turn (generating indicator, then the full reply at once —
   the live system does not stream tokens either) with a Stop button,
   per-message token annotations, attachment tray + lightbox +
   drop overlay, a queued-messages strip, a dismissible watch-pending
   banner and status line, header actions with a modal confirm, and
   composer UX (Enter-to-send, auto-scroll, send disabled while
   streaming). Loaded from partials/foot.html.

   KNOWN GAP vs the live list: drag-and-drop reordering of chats is not
   mocked here — the live chat-list.js supports reordering by dragging
   list items; the prototype list is display-only. */
(function () {
  'use strict';

  // -- mock data -----------------------------------------------------------

  // Two tiny generated SVGs (data URIs — no network) stand in for
  // uploaded images.
  var SAMPLE_IMG_A = 'data:image/svg+xml,' + encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" width="240" height="160">' +
    '<rect width="240" height="160" fill="#6415ff" opacity="0.85"/>' +
    '<text x="120" y="86" text-anchor="middle" fill="white" ' +
    'font-family="sans-serif" font-size="20">mock chart.png</text></svg>');
  var SAMPLE_IMG_B = 'data:image/svg+xml,' + encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" width="240" height="160">' +
    '<rect width="240" height="160" fill="#0d9488"/>' +
    '<text x="120" y="86" text-anchor="middle" fill="white" ' +
    'font-family="sans-serif" font-size="20">mock photo.png</text></svg>');

  // Shared geometry for image thumbnails (live pattern: a thumbnail
  // strip inside the chat bubble; the tray chips use the same sizes).
  // object-cover crops to a fixed box so mixed aspect ratios stay
  // uniform; the lightbox shows the image with its natural ratio
  // (object-contain) so it never distorts.
  var THUMB_BOX = 'h-14 w-20 rounded-box border border-base-300';
  var BUBBLE_THUMB = THUMB_BOX +
    ' object-cover cursor-zoom-in transition duration-150 ' +
    'hover:opacity-85 hover:ring-2 hover:ring-primary/50';
  var TRAY_THUMB = THUMB_BOX +
    ' object-cover cursor-zoom-in transition duration-150 ' +
    'hover:opacity-85 hover:ring-2 hover:ring-primary/60';

  // The original showcase conversation (Markdown + collapsible tool
  // bubbles) lives in its own mock chat.
  function showcaseConversation() {
    return [
      { role: 'user', text: 'Hi Ralph — what can you do?', tokens: { in: 240, out: 0 } },
      { role: 'assistant', text: 'I run your coding loops, track goals, and keep the board up to date. I can render **Markdown**, like this:\n\n- `inline code`\n- **bold** and *italics*\n\nAsk me about a goal and I will start working on it.', tokens: { in: 380, out: 420 } },
      { role: 'user', text: 'Nice. Show me a short status update.', tokens: { in: 210, out: 0 } },
      { role: 'assistant', text: 'Looking that up now.\n\n[[TOOL]]\n\nDone — both lookups came back clean.\n\n[[TOOL]]', tools: [
        { summary: '\ud83d\udd27 run_command \u2014 pytest tests/ -x', detail: 'tool_call: run_command\n{\n  "command": "pytest tests/ -x"\n}' },
        { summary: '\ud83d\udd27 read_file \u2014 docs/board-flow.md', detail: 'tool_call: read_file\n{\n  "path": "docs/board-flow.md"\n}' }
      ], tokens: { in: 640, out: 310 } },
      { role: 'assistant', text: 'All goals green: the shell and this mock chat view are the current milestones, and the test suite is passing.', tokens: { in: 720, out: 180 } }
    ];
  }

  // Each seeded chat carries a small thread of its own so switching
  // chats visibly swaps the conversation.
  function seedChats() {
    return [
      { id: 'c1', title: 'Prototype demo', updated: '2 hours ago',
        context: 12800, queued: [], watchPending: false,
        messages: showcaseConversation() },
      { id: 'c2', title: 'Screenshot overflow check', updated: 'Yesterday',
        context: 6400, queued: [], watchPending: false,
        messages: imageConversation() },
      { id: 'c5', title: 'Refactor the event bus', updated: 'Yesterday',
        context: 9600, queued: [
          { id: 'q1', text: 'Also, ping me when the loop finishes.', attachments: 1 },
          { id: 'q2', text: 'And schedule a review for Friday.', attachments: 0 }
        ], watchPending: false,
        messages: [
          { role: 'user', text: 'The event bus feels bloated — where would you start?', tokens: { in: 280, out: 0 } },
          { role: 'assistant', text: 'I scanned the publishers:\n\n[[TOOL]]\n\nThe hotspots are `events_log` (9 callers) and `board` (6). I would extract a small **Publisher** facade first; subscribers are already uniform.', tokens: { in: 540, out: 350 } },
          { role: 'user', text: 'Good. Open a goal for the facade?', tokens: { in: 190, out: 0 } },
          { role: 'assistant', text: 'Noted — a mock goal draft would land on the board here. In this prototype nothing is really created.', tokens: { in: 610, out: 160 } }
        ] },
      { id: 'c3', title: 'Weekend trip photos', updated: '3 days ago',
        context: 4200, queued: [], watchPending: true,
        messages: [
          { role: 'user', text: 'Can you watch the weather and remind me if it clears up?', tokens: { in: 220, out: 0 } },
          { role: 'assistant', text: 'Sure — I parked a watch on this chat. [[TOOL]]\n\nThe chat is paused until the watched condition fires, like the live view does with a dangling watch call.', tokens: { in: 480, out: 290 } }
        ] },
      { id: 'c4', title: 'Board hygiene sweep', updated: 'Last week',
        context: 7100, queued: [], watchPending: false,
        messages: [
          { role: 'user', text: 'Sweep the board for stale cards.', tokens: { in: 180, out: 0 } },
          { role: 'assistant', text: 'Looking around.\n\n[[TOOL]]\n\nNothing stale found — the three "In progress" cards all moved this week.', tokens: { in: 560, out: 240 } }
        ] }
    ];
  }

  // Chunked reply used to simulate streaming for a typed message.
  // Image exchange: one user bubble with a single attachment, one with
  // two (the multi-thumbnail strip), and an assistant reply that talks
  // about the image — mirroring the live pattern where a user message's
  // attachments render as a clickable strip below the bubble body.
  function imageConversation() {
    return [
      { role: 'user', text: 'Looking at your screenshot from yesterday — can you check why this panel overflows?',
        attachments: [{ name: 'screenshot.png', src: SAMPLE_IMG_A }], tokens: { in: 300, out: 0 } },
      { role: 'assistant', text: 'Looking at your screenshot: the panel content is wider than its container, so the table forces an overflow instead of wrapping. Two fixes I would try — `min-w-0` on the flex child, and `overflow-x-auto` on the table wrapper.', tokens: { in: 460, out: 380 } },
      { role: 'user', text: 'And here is the same screen on a narrow window, plus the CSS panel for context:',
        attachments: [
          { name: 'narrow-window.png', src: SAMPLE_IMG_B },
          { name: 'css-panel.png', src: SAMPLE_IMG_A }
        ], tokens: { in: 260, out: 0 } },
      { role: 'assistant', text: 'Both screenshots confirm it: at narrow widths the overflow gets worse. The fix above handles both — no changes needed to the markup.', tokens: { in: 520, out: 220 } }
    ];
  }

  // The simulated turn appends ONE complete reply after a short wait —
  // the live system does not stream tokens either (chat-stream.js adds
  // the message when the turn completes). Stop cancels the pending
  // turn, so nothing lands in the thread.
  var STREAM_REPLY = 'Sure \u2014 here is a *simulated* reply. ' +
    'The whole turn is mocked: no API calls, no SSE, and like the ' +
    'live system the full message arrives at once instead of ' +
    'streaming. Markdown like `inline code` and lists:\n\n' +
    '1. first point\n2. second point\n\n' +
    'Hit **Stop** while Ralph is generating and the turn is ' +
    'cancelled before it lands, just like the live turn_cancelled ' +
    'semantics.';

  // -- state -----------------------------------------------------------------

  var state = {
    chats: seedChats(),   // mock catalogue (newest-ish first, like the live list)
    selected: null,       // id of the selected chat (null = "Select a chat" empty state)
    nextChatId: 6,
    nextQueuedId: 3,
    nextAttachmentId: 1,
    // Per-session UI state of the OPEN chat (not persisted into the
    // catalogue when switching — mirrors the live view, where a chat
    // switch clears the pending tray, the queue overlay and the
    // composer):
    attachments: [],      // {name, src}
    streaming: false,
    turnTimer: null,      // pending simulated turn (reply not appended yet)
    scrollPinned: true
  };

  function selectedChat() {
    if (!state.selected) return null;
    return state.chats.find(function (c) { return c.id === state.selected; }) || null;
  }

  function chatById(id) {
    return state.chats.find(function (c) { return c.id === id; }) || null;
  }

  // -- helpers ---------------------------------------------------------------

  function el(id) { return document.getElementById(id); }

  // Auto-scroll: only keep the thread pinned to the newest message
  // when the user is already at/near the bottom.
  function isAtBottom(scrollBox) {
    return scrollBox.scrollHeight - scrollBox.scrollTop - scrollBox.clientHeight < 48;
  }
  function scrollBottom(scrollBox) {
    scrollBox.scrollTop = scrollBox.scrollHeight;
  }

  // Assistant text may embed `[[TOOL]]` markers pointing at a tools
  // array; the markers become collapsible bubbles in place.
  function appendMessageText(bubbleEl, text, tools) {
    var parts = String(text).split('[[TOOL]]');
    parts.forEach(function (part, index) {
      if (index > 0) {
        var tool = tools[index - 1];
        if (tool) bubbleEl.appendChild(toolCollapse(tool));
      }
      if (part) {
        var div = document.createElement('div');
        // Same pipeline as the live view: marked parses, DOMPurify
        // sanitizes (renderMarkdown in js/markdown.js), never reversed.
        div.innerHTML = (typeof renderMarkdown === 'function')
          ? renderMarkdown(part)
          : part;
        bubbleEl.appendChild(div);
      }
    });
  }

  // One collapsible tool-call bubble (daisyUI collapse): a one-line
  // summary; clicking the toggle reveals the full payload.
  function toolCollapse(tool) {
    var wrap = document.createElement('div');
    // The checkbox input carries the collapsed geometry (padding,
    // min-height); the title is pointer-only. Override both so the
    // collapsed pill hugs its one-line text with no bottom gap.
    wrap.className = 'collapse collapse-arrow bg-base-200 text-xs font-mono '
      + 'max-w-full [&>input]:p-1.5 [&>input]:min-h-0 [&>input]:pe-8'
      + ' [&>.collapse-title]:ps-1.5 [&>.collapse-title]:py-1.5'
      + ' [&>.collapse-title]:min-h-0 [&>.collapse-title]:pe-9';
    var input = document.createElement('input');
    input.type = 'checkbox';
    wrap.appendChild(input);
    var title = document.createElement('div');
    title.className = 'collapse-title opacity-70 flex items-center gap-1.5';
    title.innerHTML = protoIcon('wrench', 'h-4 w-4 shrink-0 opacity-60')
      + '<span>' + tool.summary + '</span>';
    wrap.appendChild(title);
    var content = document.createElement('div');
    content.className = 'collapse-content px-3 pb-2.5';
    var pre = document.createElement('pre');
    pre.className = 'whitespace-pre-wrap break-all';
    pre.textContent = tool.detail;
    content.appendChild(pre);
    wrap.appendChild(content);
    return wrap;
  }

  function bubbleNode(msg) {
    var side = msg.role === 'user' ? 'chat-end' : 'chat-start';
    var who = msg.role === 'user' ? 'You' : 'Ralph';
    var wrap = document.createElement('div');
    wrap.className = 'chat ' + side;
    // chat-header is a flex row: the sender name and the muted token
    // annotation sit side by side (same side of the bubble as the name,
    // consistent for user and assistant messages).
    var header = document.createElement('div');
    header.className = 'chat-header opacity-60 text-xs';
    var whoSpan = document.createElement('span');
    whoSpan.textContent = who;
    header.appendChild(whoSpan);
    var tokenText = formatMessageTokens(msg.tokens);
    if (tokenText) {
      var tokens = document.createElement('span');
      tokens.className = 'tabular-nums opacity-80 ml-2';
      tokens.textContent = tokenText;
      header.appendChild(tokens);
    }
    wrap.appendChild(header);
    var bubbleEl = document.createElement('div');
    bubbleEl.className = 'chat-bubble ' +
      (msg.role === 'user' ? 'chat-bubble-primary' : '');
    if (msg.role === 'user') {
      // The user body is a stack, not bare text: the text line (if any)
      // plus the attachment strip below it. An image-only message (no
      // text) shows just the strip, per the live pattern.
      var body = document.createElement('div');
      body.className = 'flex flex-col gap-1.5';
      if (msg.text) {
        var textLine = document.createElement('div');
        textLine.className = 'whitespace-pre-wrap break-words';
        textLine.textContent = msg.text;
        body.appendChild(textLine);
      }
      if (Array.isArray(msg.attachments) && msg.attachments.length > 0) {
        body.appendChild(attachmentStrip(msg.attachments));
      }
      bubbleEl.appendChild(body);
    } else {
      appendMessageText(bubbleEl, msg.text, msg.tools || []);
    }
    wrap.appendChild(bubbleEl);
    return wrap;
  }

  // One clickable thumbnail strip inside a bubble (the live view's
  // chat-message-attachments strip): a fixed box per image, hover
  // affordance, click opens the lightbox. Sizes match the tray chips so
  // thumbnails keep one geometry across bubble and tray.
  function attachmentStrip(attachments) {
    var strip = document.createElement('div');
    strip.className = 'flex flex-wrap gap-1.5';
    attachments.forEach(function (att) {
      var img = document.createElement('img');
      img.src = att.src;
      img.alt = att.name || 'attachment';
      img.title = (att.name || 'attachment') + ' — click to enlarge';
      img.className = BUBBLE_THUMB;
      img.addEventListener('click', function () { openLightbox(att.src); });
      strip.appendChild(img);
    });
    return strip;
  }

  // Shared lightbox opener: one full-size image, natural aspect ratio
  // (object-contain), closed by the modal backdrop or Escape.
  function openLightbox(src) {
    var lightbox = el('prototype-lightbox');
    var img = el('prototype-lightbox-img');
    if (img) img.src = src;
    if (lightbox && typeof lightbox.showModal === 'function') {
      lightbox.showModal();
    }
  }

  // -- status line ------------------------------------------------------------

  function setMessage(text, kind) {
    var line = el('prototype-message-line');
    var box = el('prototype-message-info');
    if (!line || !box || !text) {
      if (line) line.classList.add('hidden');
      return;
    }
    el('prototype-message-text').textContent = text;
    box.classList.remove('alert-info', 'alert-warning', 'alert-error');
    box.classList.add(kind === 'error' ? 'alert-error'
      : kind === 'warning' ? 'alert-warning' : 'alert-info');
    line.classList.remove('hidden');
  }

  // -- chats list panel ------------------------------------------------------

  // Per-message token annotation, formatted like the header's context
  // numbers (e.g. "1.2k in / 340 out").
  function formatCompactTokens(tokens) {
    if (tokens >= 10000) return Math.round(tokens / 1000) + 'k';
    if (tokens >= 1000) return (tokens / 1000).toFixed(1) + 'k';
    return String(tokens);
  }

  function formatMessageTokens(tokens) {
    if (!tokens) return null;
    var inPart = formatCompactTokens(tokens.in || 0) + ' in';
    if (!tokens.out) return inPart;
    return inPart + ' / ' + tokens.out + ' out';
  }

  // Relative-time label from the mock catalogue's `updated` field
  // (free-form strings like "2 hours ago", mirroring the live list's
  // formatDate output).
  function relativeTime(chat) {
    return chat.updated || '';
  }

  // One chat list item: a full-width selection button (title line + a
  // meta line with the relative time and the message count, plus a
  // queued-count badge — the live list shows title, date, and a
  // queued badge) with a daisyUI dropdown kebab pinned to the row's
  // top-right corner, always visible so the highlight stays clean and
  // nothing shifts on hover, hosting the Delete item. The dropdown is
  // absolutely positioned inside the row, so the row layout never
  // moves when the control or its menu is involved.
  function buildListItem(chat) {
    var li = document.createElement('li');
    li.className = 'p-0 relative';
    li.dataset.chatId = chat.id;

    var button = document.createElement('button');
    button.type = 'button';
    button.className = 'w-full text-left rounded-box px-3 py-2';
    var stack = document.createElement('span');
    stack.className = 'flex flex-col gap-0.5 w-full';
    var title = document.createElement('span');
    title.className = 'font-medium truncate';
    title.textContent = chat.title || 'Chat';
    var meta = document.createElement('span');
    meta.className = 'text-xs opacity-60 truncate';
    stack.appendChild(title);
    stack.appendChild(meta);
    var queuedBadge = document.createElement('span');
    queuedBadge.className = 'badge badge-sm opacity-70 self-start '
      + 'inline-flex items-center gap-1';
    stack.appendChild(queuedBadge);
    // Right padding keeps the title clear of the pinned kebab so the
    // text never runs under it.
    button.style.paddingRight = '2.75rem';
    button.appendChild(stack);
    button.addEventListener('click', function () { openChat(chat.id); });

    // daisyUI dropdown (checkbox-toggle component): clicks inside the
    // dropdown (kebab or menu) stop propagation so none of them
    // reaches the row's chat-selection handler.
    var dropdown = document.createElement('div');
    // daisyUI checkbox dropdown: the kebab checkbox opens the menu on
    // :checked; the menu also stays open while it holds focus
    // (:focus-within). The kebab is styled as a button and carries a
    // positive tabindex so tab order visits it before its own menu.
    dropdown.className = 'dropdown dropdown-end absolute top-1 right-1 z-10';
    dropdown.addEventListener('click', function (event) {
      event.stopPropagation();
    });
    var toggle = document.createElement('label');
    toggle.className = 'btn btn-ghost btn-circle btn-sm';
    toggle.innerHTML = '<svg xmlns="http://www.w3.org/2000/svg" class="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 5v.01M12 12v.01M12 19v.01M12 6a1 1 0 110-2 1 1 0 010 2zm0 7a1 1 0 110-2 1 1 0 010 2zm0 7a1 1 0 110-2 1 1 0 010 2z"/></svg>';
    // The kebab IS the checkbox (daisyUI's native toggle): Tab focuses
    // it (the kebab is styled as a button, focus ring included), Space
    // toggles :checked and opens the menu, and the menu keeps itself
    // open while it holds focus (:focus-within).
    var checkbox = document.createElement('input');
    checkbox.type = 'checkbox';
    checkbox.className = 'appearance-none focus-visible:ring-2 focus-visible:ring-primary';
    checkbox.tabIndex = 0;
    checkbox.setAttribute('aria-label', 'Chat actions for ' + (chat.title || 'chat'));
    checkbox.addEventListener('click', function (event) {
      event.stopPropagation();
    });
    toggle.appendChild(checkbox);
    var menu = document.createElement('ul');
    menu.className = 'dropdown-content menu menu-sm bg-base-100 rounded-box z-20 w-36 p-2 shadow-lg';
    var item = document.createElement('li');
    var del = document.createElement('button');
    del.type = 'button';
    del.className = 'text-error';
    del.textContent = 'Delete';
    del.addEventListener('click', function (event) {
      event.stopPropagation();
      checkbox.checked = false;
      requestDelete(chat.id);
    });
    item.appendChild(del);
    menu.appendChild(item);
    dropdown.appendChild(toggle);
    dropdown.appendChild(menu);

    li.appendChild(button);
    li.appendChild(dropdown);

        function update() {
      var selected = chat.id === state.selected;
      li.classList.toggle('bg-base-300', selected);
      button.classList.toggle('bg-base-200', selected);
      var parts = [];
      var when = relativeTime(chat);
      if (when) parts.push(when);
      var count = (chat.messages || []).length;
      if (count > 0) parts.push(count + (count === 1 ? ' message' : ' messages'));
      meta.textContent = parts.join(' \u00b7 ');
      var queued = (chat.queued || []).length;
      queuedBadge.innerHTML = protoIcon('envelope', 'h-4 w-4')
        + '<span>' + queued + '</span>';
      queuedBadge.title = queued + ' queued message' + (queued === 1 ? '' : 's');
      queuedBadge.hidden = queued <= 0;
    }

    update();
    return { node: li, update: update };
  }

  // Per-item updaters, so a selection change can restyle the list
  // in place without rebuilding the nodes.
  var listUpdates = [];

  function renderList() {
    var listEl = el('prototype-chat-list');
    if (!listEl) return;
    listEl.textContent = '';
    listUpdates = [];
    if (state.chats.length === 0) {
      var empty = document.createElement('li');
      empty.className = 'px-3 py-2 text-sm opacity-60';
      empty.textContent = "No chats yet. Click 'New Chat' to start one.";
      listEl.appendChild(empty);
      return;
    }
    state.chats.forEach(function (chat) {
      var item = buildListItem(chat);
      listEl.appendChild(item.node);
      listUpdates.push(item.update);
    });
  }
  // -- panels: empty state vs thread ------------------------------------------

  function setWatchBannerVisible(on) {
    var banner = el('prototype-watch-pending');
    if (banner) banner.classList.toggle('hidden', !on);
  }

  // Single source of truth for the empty state / thread pair (the live
  // view's chat-empty / chat-thread). With no selection: clear the
  // header so a deleted chat leaves no ghost behind.
  function syncPanels() {
    var empty = el('prototype-chat-empty');
    var thread = el('prototype-chat-thread');
    var chat = selectedChat();
    if (empty) empty.classList.toggle('hidden', Boolean(chat));
    if (thread) thread.classList.toggle('hidden', !chat);
    if (!chat) {
      var title = el('prototype-chat-title');
      if (title) title.textContent = 'Chat';
    }
  }

  // -- context usage display ---------------------------------------------------

  var CONTEXT_WINDOW = 128000;

  function formatTokenCount(tokens) {
    return Math.round(tokens / 1000) + 'k';
  }

  function renderContextUsage() {
    var usage = el('prototype-context-usage');
    if (!usage) return;
    var chat = selectedChat();
    var prompt = chat ? chat.context : 0;
    var percent = Math.round(prompt * 100 / CONTEXT_WINDOW);
    usage.textContent = formatTokenCount(prompt) + ' / '
      + formatTokenCount(CONTEXT_WINDOW) + ' (' + percent + '%)';
  }

  // -- conversation rendering ---------------------------------------------------

  function renderThread() {
    var listEl = el('prototype-chat-messages');
    var chat = selectedChat();
    if (!listEl) return;
    listEl.textContent = '';
    if (!chat) return;
    chat.messages.forEach(function (msg) {
      listEl.appendChild(bubbleNode(msg));
    });
    state.scrollPinned = true;
  }

  function renderAll(scrollBox) {
    renderThread();
    var chat = selectedChat();
    if (chat && state.scrollPinned && scrollBox) scrollBottom(scrollBox);
  }

  // -- attachments -----------------------------------------------------------

  function clearAttachments() {
    state.attachments = [];
    renderAttachmentTray();
  }

  function renderAttachmentTray() {
    var tray = el('prototype-attachment-tray');
    var chips = el('prototype-attachment-chips');
    if (!tray || !chips) return;
    chips.textContent = '';
    state.attachments.forEach(function (att) {
      var chip = document.createElement('div');
      chip.className = 'relative';
      var img = document.createElement('img');
      img.src = att.src;
      img.alt = att.name;
      img.title = att.name + ' — click to enlarge';
      img.className = TRAY_THUMB;
      img.addEventListener('click', function () { openLightbox(att.src); });
      var remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'btn btn-circle btn-xs absolute -top-1 -right-1 btn-error';
      remove.setAttribute('aria-label', 'Remove attachment');
      remove.title = 'Remove attachment';
      remove.innerHTML = protoIcon('x-mark', 'h-4 w-4');
      remove.addEventListener('click', function () {
        state.attachments = state.attachments.filter(function (a) {
          return a.id !== att.id;
        });
        renderAttachmentTray();
      });
      chip.appendChild(img);
      chip.appendChild(remove);
      chips.appendChild(chip);
    });
    // The tray wrapper itself stays visible (it carries the persistent
    // '+ mock image' shortcut); only the chip row empties out.
  }

  function addMockAttachments() {
    var samples = [
      { name: 'mock-chart.png', src: SAMPLE_IMG_A },
      { name: 'mock-photo.png', src: SAMPLE_IMG_B }
    ];
    samples.forEach(function (sample) {
      state.attachments.push({
        id: 'att' + state.nextAttachmentId++,
        name: sample.name,
        src: sample.src
      });
    });
    renderAttachmentTray();
    setMessage('2 mock images attached — this prototype never uploads anything.');
  }

  // -- queued-messages strip ---------------------------------------------------

  function renderQueue() {
    var strip = el('prototype-queue-strip');
    var rows = el('prototype-queue-rows');
    if (!strip || !rows) return;
    var chat = selectedChat();
    var queue = chat ? chat.queued : [];
    rows.textContent = '';
    queue.forEach(function (item) {
      var row = document.createElement('div');
      row.className = 'flex items-center gap-2 bg-base-200 rounded-box px-3 py-1.5 text-sm';
      var text = document.createElement('span');
      text.className = 'flex-1 truncate';
      text.textContent = item.text;
      text.title = item.text;
      row.appendChild(text);
      if (item.attachments > 0) {
        var chip = document.createElement('span');
        chip.className = 'badge badge-sm opacity-70 inline-flex items-center gap-1';
        chip.title = item.attachments + ' attachment'
          + (item.attachments === 1 ? '' : 's') + ' ride this queued message';
        chip.innerHTML = protoIcon('paper-clip', 'h-4 w-4') + item.attachments;
        row.appendChild(chip);
      }
      var remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'btn btn-circle btn-xs btn-ghost';
      remove.setAttribute('aria-label', 'Remove queued message');
      remove.title = 'Remove from queue';
      remove.innerHTML = protoIcon('x-mark', 'h-4 w-4');
      remove.addEventListener('click', function () {
        var open = selectedChat();
        if (!open) return;
        open.queued = open.queued.filter(function (q) { return q.id !== item.id; });
        renderQueue();
        renderListSelection();
      });
      row.appendChild(remove);
      rows.appendChild(row);
    });
    strip.classList.toggle('hidden', queue.length === 0);
  }

  // -- selection, create, delete -----------------------------------------------

  // Restyle the list in place (selection highlight) without rebuilding.
  function renderListSelection() {
    listUpdates.forEach(function (update) { update(); });
  }

  // Open one chat: swap the thread, header and mock state. Mirrors the
  // live open() — expansion, pending tray, queue and message line all
  // reset per open; the chat's own record (messages, queued,
  // watchPending) is the source of truth.
  function openChat(id) {
    var chat = chatById(id);
    if (!chat) return;
    stopSimulatedTurn();
    state.selected = id;
    var title = el('prototype-chat-title');
    if (title) title.textContent = chat.title || 'Chat';
    clearAttachments();
    setWatchBannerVisible(Boolean(chat.watchPending));
    renderQueue();
    renderContextUsage();
    setMessage('');
    syncPanels();
    renderListSelection();
    var listEl = el('prototype-chat-messages');
    var scrollBox = listEl ? listEl.parentElement : null;
    renderAll(scrollBox);
  }

  // New Chat: create an empty mock chat, prepend it to the catalogue
  // and select it (no confirm modal — the live list's New Chat button
  // creates immediately).
  function createChat() {
    var chat = {
      id: 'c' + state.nextChatId++,
      title: 'New Chat',
      updated: 'just now',
      context: 0,
      queued: [],
      watchPending: false,
      messages: []
    };
    state.chats.unshift(chat);
    renderList();
    openChat(chat.id);
    var input = el('prototype-chat-input');
    if (input) input.focus();
    setMessage('New mock chat started.');
  }

  // Delete: the header/list buttons open the modal confirm; the modal
  // removes the chat. Deleting the selected chat falls back to the
  // empty state (the live view's behavior).
  var pendingDeleteId = null;

  function requestDelete(id) {
    var chat = chatById(id);
    if (!chat) return;
    pendingDeleteId = id;
    var name = el('prototype-delete-chat-name');
    if (name) name.textContent = chat.title || 'Chat';
    var modal = el('prototype-delete-modal');
    if (modal && typeof modal.showModal === 'function') modal.showModal();
  }

  function confirmDelete() {
    var modal = el('prototype-delete-modal');
    if (modal && typeof modal.close === 'function') modal.close();
    var id = pendingDeleteId;
    pendingDeleteId = null;
    if (!id) return;
    if (state.selected === id) stopSimulatedTurn();
    state.chats = state.chats.filter(function (c) { return c.id !== id; });
    if (state.selected === id) state.selected = null;
    renderList();
    if (!state.selected) {
      // Fall back to the empty state, clearing any stale thread UI.
      setWatchBannerVisible(false);
      renderQueue();
      renderContextUsage();
      clearAttachments();
      setMessage('');
      syncPanels();
    }
    setMessage('Mock chat deleted.');
  }

  // -- streaming simulation -----------------------------------------------------

  function setGenerating(on) {
    var gen = el('prototype-generating');
    if (gen) gen.classList.toggle('hidden', !on);
  }

  function setStreamingControls(on) {
    var send = el('prototype-chat-send');
    var stop = el('prototype-chat-stop');
    if (send) send.disabled = on;
    if (stop) stop.classList.toggle('hidden', !on);
  }

  // Simulated turn: show the generating indicator, then append the
  // COMPLETE reply once after a short delay — the live system does not
  // stream tokens either (chat-stream.js appends the message when the
  // turn completes). Nothing partial is ever in the thread, so Stop
  // cancels the pending turn outright (turn_cancelled semantics).
  var TURN_DELAY_MS = 1400;

  function startSimulatedTurn(scrollBox) {
    var chat = selectedChat();
    if (!chat) return;
    state.streaming = true;
    setStreamingControls(true);
    setGenerating(true);

    state.turnTimer = setTimeout(function () {
      state.turnTimer = null;
      state.streaming = false;
      setStreamingControls(false);
      setGenerating(false);
      var open = selectedChat();
      if (!open) return; // chat was deleted/closed while generating
      var msg = { role: 'assistant', text: STREAM_REPLY,
        tokens: { in: 320, out: 190 } };
      open.messages.push(msg);
      var listEl = el('prototype-chat-messages');
      if (listEl) listEl.appendChild(bubbleNode(msg));
      renderListSelection();
      if (state.scrollPinned && scrollBox) scrollBottom(scrollBox);
    }, TURN_DELAY_MS);
  }

  function stopSimulatedTurn() {
    if (!state.streaming) return;
    if (state.turnTimer) {
      clearTimeout(state.turnTimer);
    }
    state.turnTimer = null;
    state.streaming = false;
    setGenerating(false);
    setStreamingControls(false);
    setMessage('Turn stopped.');
    setTimeout(function () {
      if (!state.streaming) setMessage('');
    }, 3000);
  }

  // -- wiring ----------------------------------------------------------------------

  document.addEventListener('DOMContentLoaded', function () {
    var listEl = el('prototype-chat-messages');
    var form = el('prototype-chat-composer');
    var input = el('prototype-chat-input');
    var scrollBox = listEl ? listEl.parentElement : null;
    if (!listEl || !form || !input || !scrollBox) return;

    // Initial load: no chat is selected — the "Select a chat" empty
    // state shows, mirroring the live view.
    renderList();
    syncPanels();
    renderQueue();
    renderContextUsage();

    // Keep auto-scroll pinned while the user stays at the bottom.
    scrollBox.addEventListener('scroll', function () {
      state.scrollPinned = isAtBottom(scrollBox);
    });

    // Composer: Enter sends, Shift+Enter inserts a newline.
    input.addEventListener('keydown', function (event) {
      if (event.key === 'Enter' && !event.shiftKey) {
        event.preventDefault();
        // Dispatch submit directly: requestSubmit() skips the submit
        // listener's preventDefault in some contexts, and Enter must
        // never trigger native form submission / page navigation.
        form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
      }
    });

    form.addEventListener('submit', function (event) {
      event.preventDefault();
      if (state.streaming) return; // send is disabled while streaming
      var chat = selectedChat();
      if (!chat) return; // no chat selected: empty state, nothing to send
      var text = input.value.trim();
      if (!text && state.attachments.length === 0) return;
      // Pending tray attachments ride this message: copy the data URIs
      // onto the message (the bubble renders them), then clear the tray
      // — the live pattern where attachments send with the message.
      // Rough per-message token estimate for the annotation (~4 chars
      // per token, the usual heuristic).
      var msg = { role: 'user', text: text,
        tokens: { in: Math.max(1, Math.ceil(text.length / 4)), out: 0 } };
      if (state.attachments.length > 0) {
        msg.attachments = state.attachments.map(function (att) {
          return { name: att.name, src: att.src };
        });
      }
      chat.messages.push(msg);
      listEl.appendChild(bubbleNode(msg));
      clearAttachments();
      input.value = '';
      input.focus();
      if (state.scrollPinned) scrollBottom(scrollBox);
      startSimulatedTurn(scrollBox);
    });

    el('prototype-chat-stop').addEventListener('click', stopSimulatedTurn);

    // Attachments: the paperclip opens the file input, but the user can
    // also click the tray's "+ mock image" chip to add sample images
    // without having files handy. Picked files become data URIs via
    // FileReader — nothing is ever uploaded.
    el('prototype-btn-attach').addEventListener('click', function () {
      var pick = el('prototype-file-input');
      if (pick) pick.click();
    });
    el('prototype-file-input').addEventListener('change', function () {
      var files = Array.prototype.slice.call(this.files || []);
      var self = this;
      self.value = '';
      files.forEach(function (file) {
        if (!/^image\//.test(file.type)) {
          setMessage('Only image files can be attached.', 'warning');
          return;
        }
        var reader = new FileReader();
        reader.addEventListener('load', function () {
          state.attachments.push({
            id: 'att' + state.nextAttachmentId++,
            name: file.name, src: String(reader.result)
          });
          renderAttachmentTray();
        });
        reader.addEventListener('error', function () {
          console.debug('prototype: could not read attachment', file.name);
        });
        reader.readAsDataURL(file);
      });
    });
    // Mock-sample shortcut (static markup in partials/main.html).
    var mockChip = el('prototype-btn-mock-image');
    if (mockChip) mockChip.addEventListener('click', addMockAttachments);

    // Drop overlay: visual-only mock (the live view attaches on drop;
    // the prototype only shows the overlay in reaction to drags).
    var overlay = el('prototype-drop-overlay');
    var dragDepth = 0;
    var drawerContent = overlay ? overlay.parentElement : null;
    if (drawerContent && overlay) {
      drawerContent.addEventListener('dragenter', function (event) {
        if (!event.dataTransfer) return;
        dragDepth += 1;
        overlay.classList.remove('hidden');
        overlay.classList.add('flex');
      });
      drawerContent.addEventListener('dragover', function (event) {
        event.preventDefault();
      });
      drawerContent.addEventListener('dragleave', function () {
        dragDepth = Math.max(0, dragDepth - 1);
        if (dragDepth === 0) {
          overlay.classList.add('hidden');
          overlay.classList.remove('flex');
        }
      });
      drawerContent.addEventListener('drop', function (event) {
        event.preventDefault();
        dragDepth = 0;
        overlay.classList.add('hidden');
        overlay.classList.remove('flex');
      });
    }

    // Dismissable banners.
    el('prototype-btn-cancel-watch').addEventListener('click', function () {
      var chat = selectedChat();
      if (chat) chat.watchPending = false;
      el('prototype-watch-pending').classList.add('hidden');
      renderListSelection();
      setMessage('Watch cancelled — this chat resumes normally.');
    });
    el('prototype-btn-dismiss-watch').addEventListener('click', function () {
      el('prototype-watch-pending').classList.add('hidden');
    });
    el('prototype-btn-dismiss-message').addEventListener('click', function () {
      setMessage('');
    });

    // Header actions with modal confirms (no window.confirm).
    el('prototype-btn-delete-chat').addEventListener('click', function () {
      if (state.selected) requestDelete(state.selected);
    });
    el('prototype-btn-delete-confirm').addEventListener('click', confirmDelete);

    // New Chat lives in the chats-list panel header: it creates the
    // mock chat immediately (no confirm modal), like the live view.
    el('prototype-btn-new-chat').addEventListener('click', createChat);
  });
})();
