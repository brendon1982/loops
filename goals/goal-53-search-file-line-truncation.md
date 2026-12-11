# Goal 53: Truncate over-long lines in `search_file` output (centered, like the other tools)

Depends on goal 52 (the byte-budget plumbing). Do not start until goal 52 is
done.

## The problem

`search_file` is line-oriented and prints matched lines in full. One "line"
can be a whole minified bundle, a JSONL event, or a base64 blob — the
`.ralph` logs contain single lines up to ~1.1 MB. Even with goal 52's byte
budget, a handful of huge lines would consume the entire budget and crowd
out every other match.

The codebase already improved truncation for the other tools so it is
**centered** (head + tail with a marker in the middle) rather than cutting
off the end — see `tools/run_command.py` (`head = output.read(max_output // 3)`
then tail, joined with `... [output truncated] ...`). `search_file` should
follow the same convention per line.

## What to build

1. **Per-line truncation in `tools/search_file.py`.** When a matched or
   context line exceeds a length threshold, return a centered truncation of
   that line: keep a head portion and a tail portion joined by a marker
   naming the line's true length, e.g.
   `... [line truncated: 1103031 chars] ...`. Suggested threshold: 500
   characters as a named module constant (tune if the tests suggest a better
   value, but keep it a constant, not a magic number). Apply to every line
   printed (matched lines and context lines alike).

2. **Match the existing centered-truncation style.** Mirror the
   `run_command` head/tail approach (head roughly a third, remainder as
   tail) so output looks consistent across tools. The marker must make the
   truncation obvious and report the original size.

3. **Tests** (`tools/test_search_file.py`):
   - a file with one very long matching line returns a truncated line with
     head, marker, and tail — the full line content is not present;
   - short lines are returned untouched;
   - context lines around a long match are truncated too;
   - the truncation marker reports the true line length.

## Constraints

- Line truncation is per-line and independent of goal 52's total byte
  budget; both bounds apply.
- Do not change matching semantics: a truncated line still counts as a
  match if the pattern occurs anywhere in it (matching happens on the full
  line, printing happens on the truncated line).
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- No single line in `search_file` output exceeds the threshold; long lines
  are centered-truncated with a marker reporting their true length, in the
  same style as `run_command`'s output truncation.
- A search that matches minified/JSONL content stays scannable instead of
  flooding the context window.