"""Throwaway end-to-end harness for search_file acceptance verification.

Runs the real loop engine against the live endpoint with a
locate-and-show goal, using the refined DEFAULT_PROMPT as instructions.
Records which tool the model chose, how many steps it took, and whether
the duplicate ladder stayed quiet on a single legitimate search.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from ralphman.loop.engine import run_loop
from ralphman.loop.settings import Settings
from shared.prompts import DEFAULT_PROMPT

GOAL = (
    "Locate the function `wireStream` in `ralphman/static/js/board.js` "
    "and understand its body. When you understand it, output exactly:\n"
    "\n"
    "```text\n"
    "<promise>COMPLETE</promise>\n"
    "```\n"
    "and nothing else. Do not modify any files."
)


class RecordingSink:
    def __init__(self):
        self.events = []

    def emit(self, iteration, kind, step, payload, created):
        self.events.append((iteration, kind, step, payload))

    def iteration_start(self, number, created):
        pass

    def iteration_finish(self, number, status, created, steps=None,
                         tokens=None):
        pass


def main():
    sink = RecordingSink()
    settings = Settings(max_iterations=1, max_steps=12, progress_steps=0)
    result = run_loop(
        GOAL,
        workspace=Path(__file__).parent,
        sink=sink,
        settings=settings,
        instructions=DEFAULT_PROMPT,
    )

    tool_calls = []
    dup_events = []
    for iteration, kind, step, payload in sink.events:
        if kind == "tool_call":
            tool_calls.append((step, payload.get("name"),
                               payload.get("arguments")))
        elif kind in ("duplicate_warning", "duplicate_blocked", "stuck"):
            dup_events.append((kind, step, payload))

    print("=== RESULT ===")
    print("status:", result.status)
    print("iterations:", result.iterations)
    print("error:", result.error)
    print()
    print("=== TOOL CALLS ===")
    for step, name, args in tool_calls:
        print(f"step {step}: {name} {json.dumps(args)}")
    print()
    print("=== search_file RESULTS (truncated) ===")
    results_in_order = [p for (_, k, _, p) in sink.events if k == "tool_result"]
    for (step, name, args), payload in zip(tool_calls, results_in_order):
        if name == "search_file":
            content = payload.get("result", "")
            print(f"--- step {step} search_file result ({len(content)} chars) ---")
            print(content[:1500])
            print()
    print("=== DUPLICATE LADDER EVENTS ===")
    print(dup_events if dup_events else "none (no false positives)")
    print()
    print("=== FINAL (truncated) ===")
    print(result.final[:800])


if __name__ == "__main__":
    main()
