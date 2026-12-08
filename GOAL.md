# Goal

Improve Ralph Man Chat.

## Acceptance criteria
- The selected chat message should only show if no chat is selected.
- The chat component should only show if a chat is selected.
- Deleting a chat should first release any open connections to the SQLite database because it currently fails with the message that the file is being used by another process. However, the record is removed from the chat catalogue.
- Instead of using an alert for the delete confirmation Do a in app dialogue.
- Features are unit tested.
- Unit tests pass.