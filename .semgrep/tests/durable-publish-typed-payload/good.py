# ruff: noqa: F821
from events_log import contract

# Good: payload built through a contract constructor.
events_log.publish("board", "card_moved", contract.make_card_moved(card))

# Good: constructor result passed via a local name.
payload = contract.make_goal_transition(card_id)
events_log.publish_transition("goal.transition", payload)

# Good: constructor result on an EventLog instance.
log = None
log.publish("board", "card_created",
            contract.make_card_event("card_created", card))
log.publish_transition("feature.transition",
                       contract.make_feature_transition(feature_id))
