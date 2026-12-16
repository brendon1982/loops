/* Prototype chat view — mock conversation rendering.

   Prototype-scoped script: it only touches elements inside the
   prototype shell (ids prefixed `prototype-`). There are no API
   calls; the conversation is hardcoded mock data, and sending
   appends the typed message to the list locally as a cosmetic
   effect. Loaded from partials/foot.html. */
(function () {
  'use strict';

  // Mock conversation: alternating user/assistant messages.
  var MESSAGES = [
    { role: 'user', text: 'Hi Ralph — what can you do?' },
    { role: 'assistant', text: 'I run your coding loops, track goals, and keep the board up to date. Ask me about a goal and I will start working on it.' },
    { role: 'user', text: 'Nice. Show me a short status update.' },
    { role: 'assistant', text: 'All goals green: the shell and this mock chat view are the current milestones, and the test suite is passing.' }
  ];

  function bubble(msg) {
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
    bubbleEl.textContent = msg.text;
    wrap.appendChild(bubbleEl);

    return wrap;
  }

  function render(listEl) {
    MESSAGES.forEach(function (msg) {
      listEl.appendChild(bubble(msg));
    });
    listEl.scrollTop = listEl.scrollHeight;
  }

  function appendMessage(listEl, text) {
    var msg = { role: 'user', text: text };
    MESSAGES.push(msg);
    listEl.appendChild(bubble(msg));
    listEl.scrollTop = listEl.scrollHeight;
  }

  document.addEventListener('DOMContentLoaded', function () {
    var listEl = document.getElementById('prototype-chat-messages');
    var form = document.getElementById('prototype-chat-composer');
    var input = document.getElementById('prototype-chat-input');
    if (!listEl || !form || !input) {
      return;
    }
    render(listEl);
    form.addEventListener('submit', function (event) {
      event.preventDefault();
      var text = input.value.trim();
      if (!text) {
        return;
      }
      appendMessage(listEl, text);
      input.value = '';
      input.focus();
    });
  });
})();
