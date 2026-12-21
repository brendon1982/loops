# ruff: noqa: F821
import events_log

# Bad: hand-rolled dict payload published raw.
# ruleid: durable-publish-typed-payload
events_log.publish("board", "card_moved", {"card": card})

# Bad: keyword payload, same violation.
# ruleid: durable-publish-typed-payload
events_log.publish("board", "card_moved", payload={"card": card})

# Bad: transition topic with a hand-rolled dict.
# ruleid: durable-publish-typed-payload
events_log.publish_transition("goal.transition", {"cardId": card_id})

# Bad: method-call form on an EventLog instance.
log = None
# ruleid: durable-publish-typed-payload
log.publish("board", "card_created", {"card": card})
