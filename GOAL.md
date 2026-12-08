# Goal

Add Escape handling and a focus trap to the confirm modal.

`ralphman/static/js/confirm.js` handles backdrop clicks and the Cancel/OK
buttons, but the Escape key does not cancel the dialogue, and focus can
tab out of the modal into the page behind it.

## Acceptance criteria
- Pressing Escape while the confirm modal is open cancels it (equivalent
  to clicking Cancel).
- Tab / Shift+Tab focus stays within the modal while it is open.
- Focus is returned to the opener element when the modal closes (existing
  behaviour preserved).
- Escape has no effect when the modal is closed.