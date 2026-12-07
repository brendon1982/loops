"""Tests for the shared network guard itself."""

import sys
import unittest
from pathlib import Path

# Allow running this module directly (`python tests/test_network_guard.py`)
# as well as via discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.network_guard import NetworkGuardTests  # noqa: F401

__all__ = ["NetworkGuardTests"]


if __name__ == "__main__":
    unittest.main()
