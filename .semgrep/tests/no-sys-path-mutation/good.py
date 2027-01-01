# Good: path setup goes through the shared test bootstrap, which never
# touches sys.path here; a plain read of sys.path is not a mutation.
import sys

from ralphman.testing import bootstrap  # noqa: F401

assert bootstrap.GUARANTEED_ENTRIES
