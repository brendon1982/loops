# Goal

There's currently an issue with the The end of iteration phase implementation. The agent returns a complete notification after being instructed. To update the progress. This triggers the loop to end instead of an additional iteration to happen. We either need to instruct the agent to do something different other than returning complete. Or we need to ignore the complete that comes after a end of iteration phase.

## Acceptance criteria
- This functionality has unit tests.
- The unit tests pass.