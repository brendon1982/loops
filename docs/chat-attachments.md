# Chat Image Attachments

How image attachments flow from the chat composer to the model, based on
`src/ralphman/static/js/chat.js`, `src/ralphman/chat_api/routes.py`,
`src/ralphman/chat_api/turns.py`, `src/ralphman/chats/messages.py`, and
`src/ralphman/chat_engine/context.py`.

```
 COMPOSER (chat.js)
 ──────────────────
   attach via:  [paperclip button]  [drag-drop onto composer]  [paste]
        │
        ▼
   attachment tray (thumbnails, remove-before-send)
        │  send() allows text OR attachments (or both)
        ▼
   POST /api/chats/<id>/messages
   { "text": "...", "attachments": [ {name, mime, data}, ... ] }
        │            data = base64, no data: prefix; omitted when empty
        ▼
 ROUTE (chat_api/routes.py)
   • body-size cap derived from chatImageMaxSizeMB (see below)
   • _validate_attachments: shape + per-image size limit
        │  oversized image ──► 400 naming the image
        ▼
 TURN (chat_api/turns.py send_chat_message)
   • empty text is allowed when attachments are present
   • stores the user message via chats/messages.py add_message(
         content=text, attachments=[...])  ── JSON column in chats.db
        │
        ▼
 ENGINE (chat_engine/context.py)
   • _api_content builds the multimodal API parts:
       [{type:"text",...}, {type:"image_url",...}, ...]
   • the stored transcript is never modified
        ▼
 API VIEW (GET /api/chats/<id>)
   • messages carry attachments + a "compacted" flag
   • the UI renders thumbnails in the thread; click opens the lightbox
```

## Size limit

The setting `chatImageMaxSizeMB` (default **10**, minimum 1) caps each
attachment. It is editable in the Settings UI (`settings.js`) and
validated in `settings/validation.py`. Because base64 transport inflates
the payload ~33%, the route's request-body cap is derived from the limit
(`limit_mb * 1024 * 1024 * 4 // 3` plus slack). An oversized image gets a
400 naming the image; a generic "body too large" error is translated into
the same message by `_body_too_large_error`.

## Compaction strip rule

When a chat is compacted, image parts are stripped from the **API view**
of every user message carrying attachments **except the newest one** —
the shared rule lives in `chat_engine/context.py::newest_attachment_seq`,
used by all three places so they agree:

1. `build_chat_messages` (engine) — strips image parts from the API
   content; a stripped message keeps its text, and is omitted entirely
   when its text is empty.
2. `chat_api/` — flags each stripped user message with
   `"compacted": true` in the GET response; the UI shows a "compacted"
   marker on those messages.
3. `chat_engine/tools_fn.py` — the compact tool appends a one-line note
   to the summary recording how many images were stripped.

The stored rows in `chats.db` are never touched — only the view sent to
the model and the UI.