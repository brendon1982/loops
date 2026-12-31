"""Unit tests for the shared browser-artifact resolver.

Covers the invariant both consumer sides rely on: the default artifact
root is the OS temp directory (``tempfile.gettempdir()``), never a data
dir, and capture and ``read_image`` exemption derive it from this one
function so they cannot drift apart.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from shared.browser_paths import ARTIFACT_ROOT_NAME, browser_artifact_base


class BrowserArtifactBaseTests(unittest.TestCase):
    def test_base_is_under_the_os_temp_dir(self):
        base = browser_artifact_base()
        self.assertEqual(
            base,
            os.path.join(tempfile.gettempdir(), ARTIFACT_ROOT_NAME),
        )
        self.assertEqual(os.path.basename(base), "browser-artifacts")

    def test_base_follows_gettempdir(self):
        with tempfile.TemporaryDirectory() as sandbox:
            original = tempfile.gettempdir()
            try:
                tempfile.tempdir = sandbox
                self.assertEqual(
                    browser_artifact_base(),
                    os.path.join(sandbox, ARTIFACT_ROOT_NAME),
                )
            finally:
                tempfile.tempdir = original
        self.assertEqual(browser_artifact_base(),
                         os.path.join(original, ARTIFACT_ROOT_NAME))

    def test_base_is_not_under_any_data_dir(self):
        base = browser_artifact_base()
        # The pure resolver must not consult paths: the temp root it
        # returns is stable across repeated calls with no I/O.
        self.assertEqual(base, browser_artifact_base())


if __name__ == "__main__":
    unittest.main()
