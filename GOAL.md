# Goal

Chat functionality in Ralph Man. Supporting mini chats.

## Acceptance criteria
- Chat option in the side menu.
- List of all chats with the ability to delete chats.
- Ability to start a new chat.
- Selecting an existing chat will load that chat into the current chat Component.
- Messages in the chat Are shown from oldest to newest, where the oldest are at the top of the scroll area, the newest are at the bottom.
- The same tools which are available to the Ralph loop are available to the chat.
- An individual chat is stored in a SQLite database.
- The catalogue of chats is stored in a central SQLite database.
- Functionality is unit tested.
- Unit tests pass.
- Data access is done via an abstraction. Allowing for databases to be swapped out later.
- Use existing settings for API access.