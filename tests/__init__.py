"""Test suite for the ralph loop program.

The suite is split into cohesive modules:

- ``network_guard``: fail-fast network blocking shared by all tests.
- ``test_normalize``: tool-result normalisation.
- ``test_progress_phase``: the end-of-iteration progress phase, including
  promise handling during that phase.
- ``test_progress``: PROGRESS.md updates.
- ``test_main``: ``ralph.main`` exit codes and blocked/complete output.

Run everything with ``python -m unittest discover -s tests`` from the
repository root.
"""
