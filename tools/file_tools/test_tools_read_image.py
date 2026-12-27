"""Unit tests for `tools/file_tools/read_image.py` and the ToolOutcome images field."""

import base64
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.core.outcome import ToolOutcome
from tools.file_tools.read_image import DEFAULT_MAX_IMAGE_SIZE, read_image

# A minimal but structurally valid 1x1 PNG (bytes never decoded as image).
_PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06"
    b"\x00\x00\x00\x1f\x15\xc4\x89"
    b"\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01"
    b"\x0d\n\xb5\x00"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


class ToolOutcomeImagesTests(unittest.TestCase):
    def test_images_defaults_to_none(self):
        outcome = ToolOutcome(
            result="done", exit_code=0, duration_s=0.0, timed_out=False,
            command="read_image x.png", metadata={},
        )
        self.assertIsNone(outcome.images)

    def test_images_field_accepts_payload_list(self):
        payload = {"name": "x.png", "mime": "image/png", "data": "AA=="}
        outcome = ToolOutcome(
            result="done", exit_code=0, duration_s=0.0, timed_out=False,
            command="read_image x.png", metadata={}, images=[payload],
        )
        self.assertEqual(outcome.images, [payload])


class ReadImageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name)
        (self.workspace / "pic.png").write_bytes(_PNG_BYTES)

    def tearDown(self):
        self.temp.cleanup()

    def test_valid_png(self):
        result, images = read_image("pic.png", self.workspace)
        self.assertIn("path: pic.png", result)
        self.assertIn("mime: image/png", result)
        self.assertIn(f"size: {len(_PNG_BYTES)} bytes", result)
        self.assertIn("(image attached)", result)
        self.assertEqual(len(images), 1)
        payload = images[0]
        self.assertEqual(payload["name"], "pic.png")
        self.assertEqual(payload["mime"], "image/png")
        self.assertEqual(base64.b64decode(payload["data"]), _PNG_BYTES)

    def test_valid_jpeg_mime(self):
        (self.workspace / "photo.jpg").write_bytes(b"\xff\xd8\xff\xd9")
        result, images = read_image("photo.jpg", self.workspace)
        self.assertIn("mime: image/jpeg", result)
        self.assertEqual(images[0]["mime"], "image/jpeg")

    def test_non_image_rejected(self):
        (self.workspace / "notes.txt").write_text("hello", encoding="utf-8")
        result, images = read_image("notes.txt", self.workspace)
        self.assertIn("error:", result)
        self.assertIn("not an image", result)
        self.assertIsNone(images)

    def test_missing_file(self):
        result, images = read_image("nope.png", self.workspace)
        self.assertIn("error: no such file", result)
        self.assertIsNone(images)

    def test_path_escape_rejected(self):
        result, images = read_image("../outside.png", self.workspace)
        self.assertIn("error: path escapes the workspace", result)
        self.assertIsNone(images)

    def test_oversize_rejected(self):
        result, images = read_image(
            "pic.png", self.workspace, max_image_size=10)
        self.assertIn("error:", result)
        self.assertIn("exceeds", result)
        self.assertIn("limit", result)
        self.assertIsNone(images)

    def test_empty_path(self):
        result, images = read_image("", self.workspace)
        self.assertIn("error", result)
        self.assertIsNone(images)

    def test_zero_max_image_size_rejected(self):
        result, images = read_image(
            "pic.png", self.workspace, max_image_size=0)
        self.assertIn("error", result)
        self.assertIsNone(images)

    def test_default_max_image_size_is_ten_megabytes(self):
        self.assertEqual(DEFAULT_MAX_IMAGE_SIZE, 10 * 1024 * 1024)


class BrowserArtifactExemptionTests(unittest.TestCase):
    """Screenshot paths under the browser artifacts root are allowed.

    ``browser_screenshot`` writes under the OS temp directory (not the
    workspace), resolved by the shared ``browser_artifact_base``
    resolver. The tests sandbox that resolver's temp root by pointing
    ``tempfile.tempdir`` at a temp dir -- no ``paths`` stub anywhere:
    the production failure mode was a wrong ``paths`` binding moving
    the exemption root away from the capture root, and the pure
    resolver must never depend on ``paths``.
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.workspace = base / "workspace"
        self.workspace.mkdir()
        # Sandbox the resolver's temp root: gettempdir() -> this dir.
        self._fake_temp = base / "os-temp"
        self._fake_temp.mkdir()
        self._saved_tempdir = tempfile.tempdir
        tempfile.tempdir = str(self._fake_temp)
        self.addCleanup(self._restore_tempdir)
        self.artifacts = self._fake_temp / "browser-artifacts"
        self.artifacts.mkdir(parents=True)
        shot = self.artifacts / "shot.png"
        shot.write_bytes(_PNG_BYTES)
        self.shot = shot

    def _restore_tempdir(self):
        tempfile.tempdir = self._saved_tempdir
        self._tmp.cleanup()

    def test_artifact_under_browser_root_is_read(self):
        result, images = read_image(str(self.shot), self.workspace)
        self.assertNotIn("error", result)
        self.assertIsNotNone(images)
        self.assertEqual(len(images), 1)
        self.assertEqual(images[0]["mime"], "image/png")

    def test_path_outside_the_exempt_root_still_rejected(self):
        elsewhere = self._fake_temp / "settings.json"
        elsewhere.write_text("{}")
        result, images = read_image(str(elsewhere), self.workspace)
        self.assertIn("escapes the workspace", result)
        self.assertIsNone(images)

    def test_sibling_directory_is_not_exempt(self):
        sibling = self._fake_temp / "other"
        sibling.mkdir()
        stray = sibling / "x.png"
        stray.write_bytes(_PNG_BYTES)
        result, images = read_image(str(stray), self.workspace)
        self.assertIn("escapes the workspace", result)
        self.assertIsNone(images)

    def test_exemption_needs_no_paths_module(self):
        # The production failure mode: a wrong or missing ``paths``
        # binding. The exemption resolves through the pure shared
        # resolver, so no ``paths`` stub exists or is consulted --
        # a legitimate screenshot path still reads.
        sys.modules.pop("paths", None)
        sys.modules.pop("ralphman.paths", None)
        result, images = read_image(str(self.shot), self.workspace)
        self.assertNotIn("error", result)
        self.assertEqual(len(images), 1)
        self.assertEqual(images[0]["mime"], "image/png")


if __name__ == "__main__":
    unittest.main()
