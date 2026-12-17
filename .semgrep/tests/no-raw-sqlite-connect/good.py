# ruff: noqa: F821
# Good: goes through the store's connect path.
conn = self._connect_chat(chat_id)

# The migrations machinery is also exempt, but that exemption is
# path-based (ralphman/migrations/*), not content-based, so it cannot
# be expressed as a good-fixture line: any sqlite3.connect here would
# match the rule regardless of the comment.
