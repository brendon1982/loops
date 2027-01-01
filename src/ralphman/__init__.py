"""The ``ralphman`` production package (src-layout root: ``src/``).

All modules import package-qualified (``from ralphman import paths``);
the repo root — which carries the ``tools`` package — and ``src/`` must
be importable (the test runners put ``src/`` on ``PYTHONPATH`` for
every subprocess; see ``ralphman.testing.bootstrap``).
"""
