# Progress

## Fix: ModuleNotFoundError on ralphman server launch — COMPLETE

### Root cause
`chats.py`, `board.py`, and `log_exporter.py` had a fallback import for the
"bare" server mode (where `ralphman/` itself is on `sys.path`):

```python
try:
    from ralphman.migrations import chat_migrations
except ImportError:
    import chat_migrations   # <-- broken
```

But `chat_migrations.py` / `board_migrations.py` live inside
`ralphman/migrations/`, not directly in `ralphman/`, so the bare
`import chat_migrations` can never resolve when only `ralphman/` is on
`sys.path`. The migrations package `__init__.py` already aliases the schema
modules under their bare names in `sys.modules`, but that aliasing only
happens once the package is imported — which the broken fallback prevented.

### Fix
Changed the fallback in `chats.py`, `board.py`, and `log_exporter.py` to
import the migrations package (which registers the bare-name aliases) and
pull the schema module out of it:

```python
except ImportError:
    import migrations
    chat_migrations = migrations.chat_migrations
```

### Verification
- `python -c "import server"` from `ralphman/` succeeds.
- Server launches: `python server.py --port 8123` serves HTTP 200 on `/`.
- Python tests: 329 tests, all pass (`python -m unittest discover -s ralphman/tests`).
- JS tests: 11/11 files, 25 tests, all pass (`node run-all.js`).