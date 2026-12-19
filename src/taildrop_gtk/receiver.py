"""Background Taildrop auto-receiver using `tailscale file get --loop`."""

from __future__ import annotations

import re
import subprocess
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from taildrop_gtk.tailscale import find_tailscale_bin, format_cli_error


@dataclass(frozen=True)
class ReceivedFile:
    """Record of a file moved out of the Taildrop inbox."""

    filename: str
    path: Path
    received_at: str


_MOVED_RE = re.compile(r'moved\s+"?([^"]+)"?\s+to\s+"?([^"]+)"?', re.IGNORECASE)
_WROTE_RE = re.compile(r'(?:wrote|saved|received)\s+"?([^"]+)"?', re.IGNORECASE)


def parse_receive_line(line: str, target_dir: Path) -> ReceivedFile | None:
    """Parse one verbose line from `tailscale file get --verbose`."""
    text = line.strip()
    if not text:
        return None

    now = datetime.now().strftime("%H:%M")

    match = _MOVED_RE.search(text)
    if match:
        dest = Path(match.group(2).strip())
        return ReceivedFile(filename=dest.name, path=dest, received_at=now)

    match = _WROTE_RE.search(text)
    if match:
        raw_path = Path(match.group(1).strip())
        dest = raw_path if raw_path.is_absolute() else target_dir / raw_path.name
        return ReceivedFile(filename=dest.name, path=dest, received_at=now)

    return None


class TaildropReceiver:
    """Runs `tailscale file get --loop --verbose --conflict=rename <dir>` in the background."""

    def __init__(
        self,
        target_dir: Path,
        on_received: Callable[[ReceivedFile], None] | None = None,
        on_error: Callable[[str], None] | None = None,
        on_state_change: Callable[[bool], None] | None = None,
    ) -> None:
        self.target_dir = target_dir.expanduser()
        self._on_received = on_received
        self._on_error = on_error
        self._on_state_change = on_state_change

        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._thread: threading.Thread | None = None
        self._stopping = False

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def start(self, target_dir: Path | None = None) -> None:
        if target_dir is not None:
            self.target_dir = target_dir.expanduser()

        self.stop()
        self.target_dir.mkdir(parents=True, exist_ok=True)
        binary = find_tailscale_bin()

        with self._lock:
            self._stopping = False
            self._proc = subprocess.Popen(
                [
                    binary,
                    "file",
                    "get",
                    "--loop",
                    "--verbose",
                    "--conflict=rename",
                    str(self.target_dir),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
            proc = self._proc

        if self._on_state_change:
            self._on_state_change(True)

        self._thread = threading.Thread(
            target=self._watch_process,
            args=(proc,),
            daemon=True,
            name="taildrop-receiver",
        )
        self._thread.start()

    def stop(self) -> None:
        with self._lock:
            self._stopping = True
            proc = self._proc
            self._proc = None

        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                proc.kill()

        if self._on_state_change:
            self._on_state_change(False)

    def _watch_process(self, proc: subprocess.Popen[str]) -> None:
        error_lines: list[str] = []
        assert proc.stdout is not None
        try:
            for line in proc.stdout:
                parsed = parse_receive_line(line, self.target_dir)
                if parsed is not None:
                    if self._on_received:
                        self._on_received(parsed)
                elif line.strip():
                    error_lines.append(line.strip())
        finally:
            returncode = proc.wait()
            with self._lock:
                stopping = self._stopping
                if self._proc is proc:
                    self._proc = None

            if self._on_state_change:
                self._on_state_change(False)

            if not stopping and returncode != 0 and self._on_error:
                msg = format_cli_error("\n".join(error_lines[-3:]))
                self._on_error(msg)
