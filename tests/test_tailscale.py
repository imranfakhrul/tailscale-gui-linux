"""Unit tests for the Tailscale CLI wrapper and JSON parser."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from taildrop_gtk.tailscale import (
    TailscaleError,
    format_cli_error,
    parse_status,
    send_files,
)

SAMPLE_STATUS = {
    "Version": "1.106.6",
    "BackendState": "Running",
    "CurrentTailnet": {"Name": "example@gmail.com"},
    "Health": [],
    "Self": {
        "HostName": "fakhrul-homelab",
        "DNSName": "fakhrul-homelab.tail1234.ts.net.",
        "OS": "linux",
        "TailscaleIPs": ["100.89.198.61", "fd7a:115c:a1e0::1"],
        "Online": True,
    },
    "Peer": {
        "node-mac": {
            "HostName": "MacBook Pro",
            "DNSName": "macbook-pro.tail1234.ts.net.",
            "OS": "macOS",
            "TailscaleIPs": ["100.84.2.108"],
            "Online": False,
            "NoFileSharingReason": "",
        },
        "node-iphone": {
            "HostName": "localhost",
            "DNSName": "iphone-15.tail1234.ts.net.",
            "OS": "iOS",
            "TailscaleIPs": ["100.96.115.100", "fd7a:115c:a1e0::2"],
            "Online": True,
            "NoFileSharingReason": "",
        },
        "node-win": {
            "HostName": "Desktop",
            "DNSName": "desktop-pc.tail1234.ts.net.",
            "OS": "windows",
            "TailscaleIPs": ["100.65.174.101"],
            "Online": False,
            "NoFileSharingReason": "Taildrop disabled",
        },
    },
}


class ParseStatusTests(unittest.TestCase):
    def test_parses_self_and_sorts_online_peers_first(self) -> None:
        status = parse_status(json.dumps(SAMPLE_STATUS))
        self.assertTrue(status.is_connected)
        self.assertIsNotNone(status.self_device)
        assert status.self_device is not None
        self.assertEqual(status.self_device.name, "fakhrul-homelab")
        self.assertEqual(status.self_device.ipv4, "100.89.198.61")
        self.assertEqual(status.self_device.ipv6, "fd7a:115c:a1e0::1")

        # Online peer (iphone-15) must come first, and use MagicDNS short name, not "localhost"
        self.assertEqual([p.name for p in status.peers], ["iphone-15", "desktop-pc", "macbook-pro"])
        self.assertTrue(status.peers[0].online)
        self.assertTrue(status.peers[0].can_receive_files)
        self.assertFalse(status.peers[1].can_receive_files)

    def test_invalid_json_raises_tailscale_error(self) -> None:
        with self.assertRaises(TailscaleError):
            parse_status("{not valid json")


class SendFilesTests(unittest.TestCase):
    def test_rejects_directories_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch("taildrop_gtk.tailscale.find_tailscale_bin", return_value="/usr/bin/tailscale"):
                result = send_files([Path(tmpdir)], "iphone-15")
            self.assertFalse(result.ok)
            self.assertIn("folder", result.message.lower())

    def test_appends_colon_to_target_and_returns_success(self) -> None:
        with tempfile.NamedTemporaryFile(suffix=".txt") as tmpfile:
            fake_proc = unittest.mock.Mock(returncode=0, stdout="", stderr="")
            with (
                patch("taildrop_gtk.tailscale.find_tailscale_bin", return_value="/usr/bin/tailscale"),
                patch("taildrop_gtk.tailscale.subprocess.run", return_value=fake_proc) as mock_run,
            ):
                result = send_files([Path(tmpfile.name)], "iphone-15")
            self.assertTrue(result.ok)
            called_cmd = mock_run.call_args.args[0]
            self.assertEqual(called_cmd[:3], ["/usr/bin/tailscale", "file", "cp"])
            self.assertEqual(called_cmd[-1], "iphone-15:")

    def test_formats_operator_permission_error(self) -> None:
        msg = format_cli_error("Access denied: file access denied")
        self.assertIn("sudo tailscale set --operator=$USER", msg)


if __name__ == "__main__":
    unittest.main()
