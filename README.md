# Ralph loop

A minimal Ralph loop. Each outer iteration starts a fresh model conversation;
durable memory lives in `GOAL.md`, `PROGRESS.md`, and the workspace. The model
has one tool: `run_command`, which executes a non-interactive shell command in
this directory.

No Python packages are required. Python 3.10+ is enough.

## Quick start

1. Edit `GOAL.md` until "done" is concrete.
2. Check the endpoint:

   ```bash
   curl http://127.0.0.1:8080/v1/models
   ```

3. Run one iteration first:

   ```bash
   python ralph.py --max-iterations 1
   ```

4. Run the loop:

   ```bash
   python ralph.py
   ```

On Git Bash or Linux/macOS, `./ralph.sh` is equivalent. On Windows,
`ralph.cmd` is equivalent.

## What happens

Each iteration:

1. Loads `PROMPT.md`, `GOAL.md`, and `PROGRESS.md`.
2. Starts a new chat with the local OpenAI-compatible endpoint.
3. Gives the model exactly one tool, `run_command`.
4. Executes requested commands in this directory and returns exit code and output.
5. Stops the iteration when the model stops calling tools.
6. Repeats with fresh context until `<promise>COMPLETE</promise>`,
   `<promise>BLOCKED</promise>`, or `--max-iterations`.

Per-iteration transcripts and the exact system prompt are written to
`.ralph/<timestamp>/`. That directory is git-ignored.

## Configuration

| Environment variable | Default | Meaning |
| --- | --- | --- |
| `RALPH_BASE_URL` | `http://127.0.0.1:8080/v1` | OpenAI-compatible API root |
| `RALPH_MODEL` | first `/v1/models` entry | Model id |
| `RALPH_API_KEY` | `OPENAI_API_KEY`, else empty | Bearer token |
| `RALPH_MAX_ITERATIONS` | `10` | Fresh-context iterations |
| `RALPH_MAX_STEPS` | `25` | Model/tool turns per iteration |
| `RALPH_COMMAND_TIMEOUT` | `120` | Seconds before a command is killed |
| `RALPH_MAX_OUTPUT` | `8000` | Output characters returned to the model |
| `RALPH_INTERVAL` | `1` | Seconds between iterations |
| `RALPH_SHELL` | Git Bash on Windows, `bash`/`sh` elsewhere | Shell executable |

Equivalent flags exist for most settings; see `python ralph.py --help`.

Example against this machine's endpoint:

```bash
RALPH_MODEL=Qwen4-35B-A3B python ralph.py --max-iterations 1
```

## Files

| File | Purpose |
| --- | --- |
| `ralph.py` | The loop and the only tool |
| `PROMPT.md` | System prompt; edit for project-specific rules |
| `GOAL.md` | The objective and acceptance criteria |
| `PROGRESS.md` | Durable notes between iterations |
| `.ralph/` | Transcripts, generated per run |

## Safety

This is not a sandbox. The model can run any shell command your user can run,
including commands that read or modify files outside this directory. Review
`GOAL.md` before starting, keep backups or use git, and do not put secrets in
the workspace. The loop never pushes to a remote by itself.

If a command times out, its process tree is killed. Each request retries
transient `429`/`5xx` responses up to four times.
