"""The bounded single-shot agent runner package (goal 13).

Home decision: the review agent runner lives here, as a sibling of
``ralphman/loop/`` — it shares the loop package's chat client, shell
detection, and sink protocol, but has no promise tags, no progress
record, and no stuck/duplicate machinery. The review pipeline
coordinator (goal 14) drives :func:`ralphman.agent.runner.run_agent`.
"""
