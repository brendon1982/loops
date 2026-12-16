/* Prototype chat view — feature-faithful mock conversation.

   Prototype-scoped script: it only touches elements inside the
   prototype shell (ids prefixed `prototype-`). There are no API calls
   and no SSE; the conversation, streaming reply, attachments, queue,
   watch banner, and context usage readout are all driven from hardcoded mock
   data. Feature coverage mirrors the live chat view: Markdown
   rendering (marked + DOMPurify via the shared markdown.js),
   collapsible tool-call bubbles (daisyUI collapse), a simulated
   stream with a Stop button, attachment tray + lightbox + drop
   overlay, a queued-messages strip, a dismissible watch-pending
   banner and status line, header actions with modal confirms, and
   composer UX (Enter-to-send, auto-scroll, send disabled while
   streaming). Loaded from partials/foot.html. */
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

  function mockConversation() {
    return [
      { role: 'user', text: 'Hi Ralph — what can you do?' },
      { role: 'assistant', text: 'I run your coding loops, track goals, and keep the board up to date. I can render **Markdown**, like this:\n\n- `inline code`\n- **bold** and *italics*\n\nAsk me about a goal and I will start working on it.' },
      { role: 'user', text: 'Nice. Show me a short status update.' },
      { role: 'assistant', text: 'Looking that up now.\n\n[[TOOL]]\n\nDone — both lookups came back clean.\n\n[[TOOL]]', tools: [
        { summary: '\ud83d\udd27 run_command \u2014 pytest tests/ -x', detail: 'tool_call: run_command\n{\n  "command": "pytest tests/ -x"\n}' },
        { summary: '\ud83d\udd27 read_file \u2014 docs/board-flow.md', detail: 'tool_call: read_file\n{\n  "path": "docs/board-flow.md"\n}' }
      ] },
      { role: 'assistant', text: 'All goals green: the shell and this mock chat view are the current milestones, and the test suite is passing.' }
    ];
  }

  function mockQueue() {
    return [
      { id: 'q1', text: 'Also, ping me when the loop finishes.', attachments: 1 },
      { id: 'q2', text: 'And schedule a review for Friday.', attachments: 0 }
    ];
  }

  // Chunked reply used to simulate streaming for a typed message.
  var STREAM_REPLY = 'Sure \u2014 here is a *simulated* streaming reply. ' +
    'Words arrive a few at a time, the **Stop** button halts the ' +
    'stream mid-reply, and the whole thing is mocked: no API calls, ' +
    'no SSE. Markdown like `inline code` and lists:\n\n' +
    '1. first point\n2. second point\n\n' +
    'Stop me any time and the partial reply stays in the thread, ' +
    'just like the live view keeps what arrived before cancellation.';
  var STREAM_CHUNKS = STREAM_REPLY.match(/[\s\S]{1,14}/g) || [STREAM_REPLY];

  // -- state -----------------------------------------------------------------

  var state = {
    messages: mockConversation(),
    queue: mockQueue(),
    attachments: [],       // {name, src}
    streaming: false,
    streamTimer: null,
    streamAbort: null,     // non-null while a stream is being stopped
    nextQueuedId: 3,
    nextAttachmentId: 1,
    scrollPinned: true
  };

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
    title.className = 'collapse-title opacity-70';
    title.textContent = tool.summary;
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
    var header = document.createElement('div');
    header.className = 'chat-header opacity-60 text-xs';
    header.textContent = who;
    wrap.appendChild(header);
    var bubbleEl = document.createElement('div');
    bubbleEl.className = 'chat-bubble ' +
      (msg.role === 'user' ? 'chat-bubble-primary' : '');
    if (msg.role === 'user') {
      bubbleEl.textContent = msg.text;
    } else {
      appendMessageText(bubbleEl, msg.text, msg.tools || []);
    }
    wrap.appendChild(bubbleEl);
    return wrap;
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

  function startSimulatedStream(scrollBox) {
    var listEl = el('prototype-chat-messages');
    state.streaming = true;
    state.streamAbort = null;
    setStreamingControls(true);
    setMessage('Thinking...');
    setGenerating(true);

    var wrap = document.createElement('div');
    wrap.className = 'chat chat-start';
    var header = document.createElement('div');
    header.className = 'chat-header opacity-60 text-xs';
    header.textContent = 'Ralph';
    wrap.appendChild(header);
    var bubbleEl = document.createElement('div');
    bubbleEl.className = 'chat-bubble';
    wrap.appendChild(bubbleEl);
    listEl.appendChild(wrap);

    var chunks = STREAM_CHUNKS.slice();
    var received = [];
    var firstTick = true;

    function finish(completed) {
      state.streaming = false;
      state.streamTimer = null;
      state.streamAbort = null;
      setGenerating(false);
      setStreamingControls(false);
      if (completed) {
        setMessage('');
      } else {
        setMessage('Turn stopped.');
        setTimeout(function () {
          if (!state.streaming) setMessage('');
        }, 3000);
      }
    }

    state.streamTimer = setInterval(function () {
      if (firstTick) {
        // The first tick clears the "Thinking..." line — the reply has
        // begun arriving.
        firstTick = false;
        setMessage('');
      }
      if (state.streamAbort) {
        // A stop landed between ticks: keep what arrived, end cleanly.
        finish(false);
        return;
      }
      if (!chunks.length) {
        finish(true);
        return;
      }
      received.push(chunks.shift());
      appendMessageText(bubbleEl, received.join(''), []);
      if (state.scrollPinned) scrollBottom(scrollBox);
    }, 90);
  }

  function stopSimulatedStream() {
    if (!state.streaming) return;
    // Halting is immediate: cancel any pending tick and end the turn,
    // keeping the text that has already arrived in the bubble.
    if (state.streamTimer) {
      clearInterval(state.streamTimer);
    }
    if (state.streamAbort) return;
    state.streamAbort = true;
    state.streaming = false;
    state.streamTimer = null;
    setGenerating(false);
    setStreamingControls(false);
    setMessage('Turn stopped.');
    setTimeout(function () {
      if (!state.streaming) setMessage('');
    }, 3000);
  }

  // -- attachments -----------------------------------------------------------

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
      img.className = 'h-14 w-20 object-cover rounded-box border border-base-300 cursor-zoom-in';
      img.addEventListener('click', function () {
        var lightbox = el('prototype-lightbox');
        el('prototype-lightbox-img').src = att.src;
        if (lightbox && typeof lightbox.showModal === 'function') {
          lightbox.showModal();
        }
      });
      var remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'btn btn-circle btn-xs absolute -top-1 -right-1 btn-error';
      remove.setAttribute('aria-label', 'Remove attachment');
      remove.innerHTML = '&times;';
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
    tray.classList.toggle('hidden', state.attachments.length === 0);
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
    rows.textContent = '';
    state.queue.forEach(function (item) {
      var row = document.createElement('div');
      row.className = 'flex items-center gap-2 bg-base-200 rounded-box px-3 py-1.5 text-sm';
      var text = document.createElement('span');
      text.className = 'flex-1 truncate';
      text.textContent = item.text;
      text.title = item.text;
      row.appendChild(text);
      if (item.attachments > 0) {
        var chip = document.createElement('span');
        chip.className = 'badge badge-sm opacity-70';
        chip.title = item.attachments + ' attachment'
          + (item.attachments === 1 ? '' : 's') + ' ride this queued message';
        chip.textContent = '\ud83d\udcce ' + item.attachments;
        row.appendChild(chip);
      }
      var remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'btn btn-circle btn-xs btn-ghost';
      remove.setAttribute('aria-label', 'Remove queued message');
      remove.title = 'Remove from queue';
      remove.innerHTML = '&times;';
      remove.addEventListener('click', function () {
        state.queue = state.queue.filter(function (q) { return q.id !== item.id; });
        renderQueue();
      });
      row.appendChild(remove);
      rows.appendChild(row);
    });
    strip.classList.toggle('hidden', state.queue.length === 0);
  }

  // -- context usage display ---------------------------------------------------

  // Mock token counts: a plausible mid-conversation prompt size inside
  // a 128k context window.
  var CONTEXT_PROMPT = 12800;
  var CONTEXT_WINDOW = 128000;

  function formatTokenCount(tokens) {
    return Math.round(tokens / 1000) + 'k';
  }

  function renderContextUsage() {
    var usage = el('prototype-context-usage');
    if (!usage) return;
    var percent = Math.round(CONTEXT_PROMPT * 100 / CONTEXT_WINDOW);
    usage.textContent = formatTokenCount(CONTEXT_PROMPT) + ' / '
      + formatTokenCount(CONTEXT_WINDOW) + ' (' + percent + '%)';
  }

  // -- conversation actions -------------------------------------------------------

  function renderAll(scrollBox) {
    var listEl = el('prototype-chat-messages');
    listEl.textContent = '';
    state.messages.forEach(function (msg) {
      listEl.appendChild(bubbleNode(msg));
    });
    if (state.scrollPinned) scrollBottom(scrollBox);
  }

  function resetToMock(scrollBox) {
    stopSimulatedStream();
    state.messages = mockConversation();
    state.scrollPinned = true;
    renderAll(scrollBox);
  }

  // -- wiring ----------------------------------------------------------------------

  document.addEventListener('DOMContentLoaded', function () {
    var listEl = el('prototype-chat-messages');
    var form = el('prototype-chat-composer');
    var input = el('prototype-chat-input');
    var scrollBox = listEl ? listEl.parentElement : null;
    if (!listEl || !form || !input || !scrollBox) return;

    renderAll(scrollBox);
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
        form.requestSubmit();
      }
    });

    form.addEventListener('submit', function (event) {
      event.preventDefault();
      if (state.streaming) return; // send is disabled while streaming
      var text = input.value.trim();
      if (!text) return;
      var msg = { role: 'user', text: text };
      state.messages.push(msg);
      listEl.appendChild(bubbleNode(msg));
      input.value = '';
      input.focus();
      if (state.scrollPinned) scrollBottom(scrollBox);
      startSimulatedStream(scrollBox);
    });

    el('prototype-chat-stop').addEventListener('click', stopSimulatedStream);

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
      el('prototype-watch-pending').classList.add('hidden');
      setMessage('Watch cancelled — this chat resumes normally.');
    });
    el('prototype-btn-dismiss-watch').addEventListener('click', function () {
      el('prototype-watch-pending').classList.add('hidden');
    });
    el('prototype-btn-dismiss-message').addEventListener('click', function () {
      setMessage('');
    });

    // Header actions with modal confirms (no window.confirm).
    var deleteModal = el('prototype-delete-modal');
    var newChatModal = el('prototype-new-chat-modal');
    el('prototype-btn-delete-chat').addEventListener('click', function () {
      if (deleteModal && typeof deleteModal.showModal === 'function') {
        deleteModal.showModal();
      }
    });
    el('prototype-btn-delete-confirm').addEventListener('click', function () {
      if (deleteModal && typeof deleteModal.close === 'function') {
        deleteModal.close();
      }
      resetToMock(scrollBox);
      setMessage('Mock chat deleted — the thread reset to the sample conversation.');
    });
    el('prototype-btn-new-chat').addEventListener('click', function () {
      if (newChatModal && typeof newChatModal.showModal === 'function') {
        newChatModal.showModal();
      }
    });
    el('prototype-btn-new-chat-confirm').addEventListener('click', function () {
      if (newChatModal && typeof newChatModal.close === 'function') {
        newChatModal.close();
      }
      resetToMock(scrollBox);
      setMessage('New mock chat started.');
    });
  });
})();
