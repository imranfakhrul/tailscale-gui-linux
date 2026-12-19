"""Unit tests for the Taildrop background receiver parser."""

from __future__ import annotations

import unittest
from pathlib import Path

from taildrop_gtk.receiver import parse_receive_line


class ParseReceiveLineTests(unittest.TestCase):
    def test_parses_moved_line(self) -> None:
        line = 'Moved "IMG_0421.JPG" to "/home/fakhrul/Downloads/IMG_0421.JPG"'
        parsed = parse_receive_line(line, Path("/home/fakhrul/Downloads"))
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.filename, "IMG_0421.JPG")
        self.assertEqual(parsed.path, Path("/home/fakhrul/Downloads/IMG_0421.JPG"))

    def test_parses_wrote_line(self) -> None:
        line = "wrote /home/fakhrul/Downloads/report.pdf"
        parsed = parse_receive_line(line, Path("/home/fakhrul/Downloads"))
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.filename, "report.pdf")
        self.assertEqual(parsed.path, Path("/home/fakhrul/Downloads/report.pdf"))

    def test_ignores_unrelated_output(self) -> None:
        self.assertIsNone(parse_receive_line("waiting for files...", Path("/tmp")))
        self.assertIsNone(parse_receive_line("", Path("/tmp")))


if __name__ == "__main__":
    unittest.main()
