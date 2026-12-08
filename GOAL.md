# Goal

Fix the double-boxed "Config" panel in the Logs view run detail.

In `ralphman/static/partials/view-logs.html` the class `run-config` is
applied to both the wrapper div and the inner `<pre>`:

    <div class="run-config">
      <h3>Config</h3>
      <pre id="run-config" class="run-config"></pre>
    </div>

The CSS rule `.run-config` in `ralphman/static/css/runs.css` (background,
border, padding, monospace font, `max-height: 40vh`, overflow) matches the
wrapper div too, producing a box-in-box with the heading rendered in
monospace inside a scrollable bordered panel.

## Acceptance criteria
- Only the `<pre>` (or only the wrapper) carries the bordered/monospace
  panel styling — not both.
- The "Config" heading renders in the normal UI font, outside the
  scrollable code box.
- The config content remains scrollable when it exceeds the max height.