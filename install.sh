#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="${HOME}/.local/bin"
APP_DIR="${HOME}/.local/share/applications"
ICON_DIR="${HOME}/.local/share/icons/hicolor/scalable/apps"
SYSTEMD_DIR="${HOME}/.config/systemd/user"

mkdir -p "${BIN_DIR}" "${APP_DIR}" "${ICON_DIR}"

# 1. Create launcher wrapper in ~/.local/bin/taildrop-gtk
cat > "${BIN_DIR}/taildrop-gtk" <<EOF
#!/usr/bin/env bash
export PYTHONPATH="${REPO_DIR}/src\${PYTHONPATH:+:\${PYTHONPATH}}"
exec /usr/bin/python3 -m taildrop_gtk "\$@"
EOF
chmod +x "${BIN_DIR}/taildrop-gtk"

# 2. Install scalable icon
cp "${REPO_DIR}/data/taildrop-gtk.svg" "${ICON_DIR}/taildrop-gtk.svg"

# 3. Install desktop entry
sed "s|@EXEC_PATH@|${BIN_DIR}/taildrop-gtk|g" \
    "${REPO_DIR}/data/taildrop-gtk.desktop.in" \
    > "${APP_DIR}/taildrop-gtk.desktop"

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "${APP_DIR}" >/dev/null 2>&1 || true
fi

echo "Installed Taildrop desktop app:"
echo "  Launcher: ${BIN_DIR}/taildrop-gtk"
echo "  Desktop:  ${APP_DIR}/taildrop-gtk.desktop"
echo "  Icon:     ${ICON_DIR}/taildrop-gtk.svg"

# 4. Optional always-on background receiver service
if [[ "${1:-}" == "--with-service" ]]; then
    mkdir -p "${SYSTEMD_DIR}"
    cp "${REPO_DIR}/data/taildrop-receive.service" "${SYSTEMD_DIR}/taildrop-receive.service"
    systemctl --user daemon-reload
    systemctl --user enable --now taildrop-receive.service
    echo "Enabled always-on background receiver: taildrop-receive.service (saving to ~/Downloads)"
fi
