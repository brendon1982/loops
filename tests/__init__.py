"""Test suite for the ralph loop program.

The suite is split into cohesive modules:

- ``network_guard``: fail-fast network blocking shared by all tests.
- ``test_normalize``: tool-result normalisation.
- ``test_duplicate_flow``: the duplicate-command warn/block ladder with
  a fully stubbed tool layer.
- ``test_duplicate_tools``: the same ladder exercised against the real
  tool implementations (read_file, write_file, edit_file, run_command).
- ``test_progress_phase``: the end-of-iteration progress phase, including
  promise handling during that phase.
- ``test_progress``: PROGRESS.md updates on stuck iterations.
- ``test_main``: ``ralph.main`` exit codes and blocked/complete output.

Run everything with ``python -m unittest discover -s tests`` from the
repository root.
"""
