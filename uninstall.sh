#!/usr/bin/env bash
set -euo pipefail

BIN_FILE="${HOME}/.local/bin/taildrop-gtk"
DESKTOP_FILE="${HOME}/.local/share/applications/taildrop-gtk.desktop"
ICON_FILE="${HOME}/.local/share/icons/hicolor/scalable/apps/taildrop-gtk.svg"
SERVICE_FILE="${HOME}/.config/systemd/user/taildrop-receive.service"

if systemctl --user is-enabled taildrop-receive.service >/dev/null 2>&1 || \
   systemctl --user is-active taildrop-receive.service >/dev/null 2>&1; then
    systemctl --user disable --now taildrop-receive.service || true
fi

rm -f "${BIN_FILE}" "${DESKTOP_FILE}" "${ICON_FILE}" "${SERVICE_FILE}"

if command -v systemctl >/dev/null 2>&1; then
    systemctl --user daemon-reload || true
fi

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "${HOME}/.local/share/applications" >/dev/null 2>&1 || true
fi

echo "Uninstalled Taildrop desktop app and background service."
