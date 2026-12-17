# ruff: noqa: F821
import sqlite3

# Bad: raw connect skips the store's migration machinery.
# ruleid: no-raw-sqlite-connect
conn = sqlite3.connect("chats.db")

# Good: the store's connect path runs migrations.
conn = self._connect_chat(chat_id)
