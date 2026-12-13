"""Fixture for `code_search_def` tests.

Contains a class, its methods, standalone functions, a decorated
function, and decoy variables whose names are similar to (but not
equal to) the class and function names -- these must NOT be matched.
"""


class Foo:
    """A sample class."""

    def bar(self):
        """A method."""
        return 1

    def _baz(self):
        """A private method."""
        return 2


def quux(x):
    """A standalone function."""
    return x


@decorator
def decorated_fn():
    """A decorated function."""
    return None


# Decoys: similar names that must never match Foo / quux.
FooConfig = 1
quux_helper = 2
FooRegistry = {"a": 1}
