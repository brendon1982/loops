# ruff: noqa: F821
import os
import sys

# Good: ordinary imports and reads of sys.path are fine; only
# mutations (insert/append/remove) are gated.
current = sys.path[:]
print(sys.path)

# Good: environment changes are not path mutations.
os.environ["PYTHONPATH"] = "/repo/src"

# Good: a plain local import needs no path hack.
import json
