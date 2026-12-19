"""Thin, testable wrapper around the local Tailscale CLI."""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence


class TailscaleError(RuntimeError):
    """Raised when a Tailscale CLI call fails or returns unusable output."""


@dataclass(frozen=True)
class Device:
    """A single node on the user's tailnet (self or peer)."""

    name: str
    hostname: str
    dns_name: str
    ipv4: str
    ipv6: str
    os_name: str
    online: bool
    active: bool = False
    is_self: bool = False
    no_file_sharing_reason: str = ""

    @property
    def target_name(self) -> str:
        """Name passed to `tailscale file cp <files> <target>:`."""
        return self.name or self.ipv4

    @property
    def can_receive_files(self) -> bool:
        return not self.no_file_sharing_reason


@dataclass(frozen=True)
class TailscaleStatus:
    """Parsed snapshot of `tailscale status --json`."""

    backend_state: str
    self_device: Device | None
    peers: list[Device] = field(default_factory=list)
    tailnet_name: str = ""
    version: str = ""
    health: list[str] = field(default_factory=list)

    @property
    def is_connected(self) -> bool:
        return self.backend_state == "Running"


@dataclass(frozen=True)
class SendResult:
    """Outcome of a `tailscale file cp` call."""

    ok: bool
    target: str
    files: list[str]
    message: str


def _pick_ips(ips: list[str] | None) -> tuple[str, str]:
    ipv4 = ""
    ipv6 = ""
    for ip in ips or []:
        if ":" in ip:
            if not ipv6:
                ipv6 = ip
        else:
            if not ipv4:
                ipv4 = ip
    return ipv4, ipv6


def _short_name(dns_name: str, hostname: str) -> str:
    clean_dns = (dns_name or "").strip().rstrip(".")
    if clean_dns:
        return clean_dns.split(".")[0]
    return (hostname or "").strip()


def _parse_node(raw: dict, *, is_self: bool) -> Device:
    dns_name = str(raw.get("DNSName") or "").rstrip(".")
    hostname = str(raw.get("HostName") or "")
    ipv4, ipv6 = _pick_ips(raw.get("TailscaleIPs"))
    return Device(
        name=_short_name(dns_name, hostname),
        hostname=hostname,
        dns_name=dns_name,
        ipv4=ipv4,
        ipv6=ipv6,
        os_name=str(raw.get("OS") or ""),
        online=bool(raw.get("Online", False)),
        active=bool(raw.get("Active", False)),
        is_self=is_self,
        no_file_sharing_reason=str(raw.get("NoFileSharingReason") or ""),
    )


def parse_status(raw_json: str) -> TailscaleStatus:
    """Parse JSON output from `tailscale status --json`."""
    try:
        data = json.loads(raw_json)
    except json.JSONDecodeError as exc:
        raise TailscaleError(f"Could not parse Tailscale status JSON: {exc}") from exc

    self_raw = data.get("Self")
    self_device = _parse_node(self_raw, is_self=True) if isinstance(self_raw, dict) else None

    peers_raw = data.get("Peer") or {}
    peers: list[Device] = []
    if isinstance(peers_raw, dict):
        for node in peers_raw.values():
            if isinstance(node, dict):
                peers.append(_parse_node(node, is_self=False))

    peers.sort(key=lambda d: (not d.online, d.name.lower()))

    tailnet_info = data.get("CurrentTailnet") or {}
    tailnet_name = str(tailnet_info.get("Name") or "") if isinstance(tailnet_info, dict) else ""
    health = [str(item) for item in (data.get("Health") or []) if item]

    return TailscaleStatus(
        backend_state=str(data.get("BackendState") or "Unknown"),
        self_device=self_device,
        peers=peers,
        tailnet_name=tailnet_name,
        version=str(data.get("Version") or ""),
        health=health,
    )


def find_tailscale_bin() -> str:
    """Return the path to the `tailscale` executable or raise TailscaleError."""
    binary = shutil.which("tailscale")
    if not binary:
        raise TailscaleError(
            "Tailscale CLI was not found in PATH. Install Tailscale from https://tailscale.com/download/linux"
        )
    return binary


def get_status(timeout: float = 8.0) -> TailscaleStatus:
    """Run `tailscale status --json` and return a parsed TailscaleStatus."""
    binary = find_tailscale_bin()
    try:
        proc = subprocess.run(
            [binary, "status", "--json"],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise TailscaleError("Timed out waiting for tailscaled to respond.") from exc
    except OSError as exc:
        raise TailscaleError(f"Failed to run tailscale: {exc}") from exc

    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout).strip()
        raise TailscaleError(err or f"tailscale status exited with code {proc.returncode}")

    return parse_status(proc.stdout)


def format_cli_error(stderr: str) -> str:
    """Turn common Tailscale CLI errors into short, actionable messages."""
    text = (stderr or "").strip()
    lower = text.lower()
    if "access denied" in lower or "permission denied" in lower or "operator" in lower:
        return (
            "Permission denied by tailscaled. Run this once in your terminal:\n"
            "sudo tailscale set --operator=$USER"
        )
    return text or "Tailscale command failed."


def send_files(
    file_paths: Sequence[Path | str],
    target_name: str,
    timeout: float = 300.0,
) -> SendResult:
    """Send one or more files to a Tailscale peer using `tailscale file cp`."""
    binary = find_tailscale_bin()
    resolved: list[Path] = [Path(p).expanduser() for p in file_paths]
    names = [p.name for p in resolved]

    if not resolved:
        return SendResult(ok=False, target=target_name, files=[], message="No files selected.")

    for path in resolved:
        if not path.exists():
            return SendResult(
                ok=False,
                target=target_name,
                files=names,
                message=f"File not found: {path.name}",
            )
        if path.is_dir():
            return SendResult(
                ok=False,
                target=target_name,
                files=names,
                message=f"'{path.name}' is a folder. Taildrop sends files only — zip the folder first.",
            )

    target_arg = target_name if target_name.endswith(":") else f"{target_name}:"
    cmd = [binary, "file", "cp", *[str(p) for p in resolved], target_arg]

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return SendResult(
            ok=False,
            target=target_name,
            files=names,
            message="File transfer timed out.",
        )
    except OSError as exc:
        return SendResult(
            ok=False,
            target=target_name,
            files=names,
            message=f"Failed to run tailscale: {exc}",
        )

    if proc.returncode != 0:
        return SendResult(
            ok=False,
            target=target_name,
            files=names,
            message=format_cli_error(proc.stderr or proc.stdout),
        )

    label = names[0] if len(names) == 1 else f"{len(names)} files"
    return SendResult(
        ok=True,
        target=target_name,
        files=names,
        message=f"Sent {label} to {target_name}",
    )
