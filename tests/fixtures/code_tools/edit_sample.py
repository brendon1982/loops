"""Fixture for `code_edit_node` tests.

Contains a class with two methods, a standalone function, a decorated
function, and non-ASCII content that must round-trip through edits.
"""

GREETING = "héllo — wörld ✓"


class Widget:
    """A sample class."""

    def spin(self):
        """First method."""
        return 1

    def stop(self):
        """Second method."""
        return 2


def standalone(x):
    """A standalone function."""
    return x + 1


@decorator
def decorated_fn():
    """A decorated function."""
    return None