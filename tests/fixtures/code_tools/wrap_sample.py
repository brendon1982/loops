"""Fixture for `code_wrap_node` tests.

Contains a standalone function, a class with methods, a decorated
function, and a nested class-inside-class layout for indentation tests.
"""


def standalone(x):
    """A standalone function."""
    return x + 1


@decorator
def decorated_fn():
    """A decorated function."""
    return None


class Widget:
    """A sample class."""

    def spin(self):
        """First method."""
        return 1

    def stop(self):
        """Second method."""
        return 2


class Outer:
    """Outer class for nesting tests."""

    class Inner:
        """Inner class, nested two levels deep."""

        def deep(self):
            """Method inside a class inside another class."""
            return 1