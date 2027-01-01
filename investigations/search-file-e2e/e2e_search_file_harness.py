"""Throwaway end-to-end harness for search_file acceptance verification.

Runs the real loop engine against the live endpoint with a
locate-and-show goal, using the refined DEFAULT_PROMPT as instructions.
Records which tool the model chose and how many steps it took.
"""
import json
import sys
from pathlib import Path

# nosemgrep: no-sys-path-mutation -- throwaway investigation harness predating the src-layout conversion; not worth churn on a dead script.
sys.path.insert(0, str(Path(__file__).parent))  # nosemgrep: no-sys-path-mutation

from ralphman.loop.engine import run_loop
from ralphman.loop.settings import Settings
from ralphman.shared.prompts import DEFAULT_PROMPT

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
    for iteration, kind, step, payload in sink.events:
        if kind == "tool_call":
            tool_calls.append((step, payload.get("name"),
                               payload.get("arguments")))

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

    print("=== FINAL (truncated) ===")
    print(result.final[:800])


if __name__ == "__main__":
    main()
