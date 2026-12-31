# Error surfacing: toasts vs. status lines

How a failure or outcome reaches the user. The runtime channel is the
toast host (`src/ralphman/static/js/toast.js`, `<toast-host>`); inline
`.status-line` elements (see `docs/css-components.md`) are the
secondary channel.

## Channel rules

1. **A user-actionable failure always toasts.** Any error the user can
   do something about — a failed save, a refused start, a failed
   refresh — fires `toast(err.message, "error")`. An inline status line
   may repeat it, but never *solely* carries it: lines are per-surface
   and easy to miss once the user's attention moves elsewhere.
2. **Inline lines are secondary channels.** Each surface that has a
   `.status-line` writes its errors there in addition to (not instead
   of) the toast, so the message stays readable in place.
3. **Success/info outcomes**: info/success toast when the outcome is
   the point of the interaction (a save confirmation, a create); the
   surface's own line is fine where the line doubles as quiet feedback
   (form results, quiet refreshes).
4. **The severity vocabulary** (toast.js): `error` and `warning`
   persist until dismissed with the close button; `info` and
   `success` fade out automatically. Persistent severities are for
   things the user must read; transient ones are for confirmation.
5. **Supervision/background failures toast alone.** An outcome with no
   form to mark up (start/stop/delete on a workspace row) does not
   need a third channel; the toast is the whole answer.

## Per-surface inline lines

The `.status-line` elements that remain as secondary channels:

| Line | Surface |
| --- | --- |
| `#goal-message` | Goal dialog |
| `#feature-message` | Feature dialog |
| Settings page line | Settings |
| Workspaces list + form lines | Workspaces |

Dialogs keep their own line because a dialog can be dismissed while a
toast is still in flight — the line is the durable in-context record
while the dialog is open.

## Reference pattern

`src/ralphman/static/js/settings.js` is the worked example: a validation
failure answers on three channels — error toast, the offending field's
error state, and the inline line. Workspaces mirrors it; supervision
actions (rule 5) toast alone.