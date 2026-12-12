"""Sample Python file for the code-tools foundation tests.

Contains a class with two methods (one private), a standalone function,
a decorator, and a non-ASCII string literal.
"""


class SchedulerService:
    """Schedules things."""

    def run(self, job):
        """Run a job."""
        return job.execute()

    def _cleanup(self):
        """Private helper."""
        pass


def helper(x):
    """Standalone function."""
    return x + 1


@decorator
def decorated():
    """A decorated function."""
    return None


MESSAGE = "héllo — wörld ✓ 日本語"
