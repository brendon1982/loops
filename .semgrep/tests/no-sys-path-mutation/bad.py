# ruff: noqa: F821
import sys

# Bad: a test helper wiring repo subdirs onto the import path.
# ruleid: no-sys-path-mutation
sys.path.insert(0, "/repo/src/ralphman")

# Bad: append is gated too.
# ruleid: no-sys-path-mutation
sys.path.append("/repo/tools")

# Bad: remove is gated as well.
# ruleid: no-sys-path-mutation
sys.path.remove("/repo")
