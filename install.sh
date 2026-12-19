#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="${HOME}/.local/bin"
APP_DIR="${HOME}/.local/share/applications"
ICON_DIR="${HOME}/.local/share/icons/hicolor/scalable/apps"
SYSTEMD_DIR="${HOME}/.config/systemd/user"

WITH_SERVICE=false
AUTO_YES=false

for arg in "$@"; do
    case "$arg" in
        --with-service) WITH_SERVICE=true ;;
        -y|--yes)       AUTO_YES=true ;;
        -h|--help)
            echo "Usage: ./install.sh [--with-service] [--yes]"
            echo "  --with-service  Also enable background systemd auto-receiver (runs even when GUI is closed)"
            echo "  -y, --yes       Accept prompts automatically"
            exit 0
            ;;
        *)
            echo "Unknown option: $arg" >&2
            exit 1
            ;;
    esac
done

confirm() {
    local prompt="$1"
    local default="${2:-Y}"
    if [[ "$AUTO_YES" == true ]]; then
        return 0
    fi
    if [[ ! -t 0 ]]; then
        [[ "$default" == "Y" ]] && return 0 || return 1
    fi
    local hint="[Y/n]"
    [[ "$default" == "N" ]] && hint="[y/N]"
    read -r -p "${prompt} ${hint} " reply || true
    reply="${reply:-$default}"
    [[ "$reply" =~ ^[Yy]$ ]]
}

# ------------------------------------------------------------------
# 1. Ensure official Tailscale CLI is installed (and handle Snap)
# ------------------------------------------------------------------
install_official_tailscale() {
    if ! command -v curl >/dev/null 2>&1; then
        echo "Error: curl is required to download Tailscale. Install curl first and re-run ./install.sh." >&2
        exit 1
    fi
    curl -fsSL https://tailscale.com/install.sh | sh
    if command -v systemctl >/dev/null 2>&1; then
        sudo systemctl enable --now tailscaled || true
    fi
}

HAS_SNAP_TAILSCALE=false
if command -v snap >/dev/null 2>&1 && snap list tailscale >/dev/null 2>&1; then
    HAS_SNAP_TAILSCALE=true
fi

if [[ "$HAS_SNAP_TAILSCALE" == true ]]; then
    if [[ -x "/usr/bin/tailscale" ]]; then
        echo "Both the official Tailscale package and the Snap version are installed."
        if confirm "Remove the duplicate Snap version of Tailscale (recommended to avoid daemon conflicts)?" "Y"; then
            sudo snap remove tailscale
        fi
    else
        echo "Snap version of Tailscale detected. Snap confinement blocks Taildrop from reading/writing normal folders like ~/Downloads."
        if confirm "Remove the Snap version and install the official Tailscale package from tailscale.com instead?" "Y"; then
            sudo snap remove tailscale
            install_official_tailscale
        else
            echo "Keeping the Snap version. Note: Taildrop file transfers outside ~/snap/tailscale/common may fail."
        fi
    fi
elif ! command -v tailscale >/dev/null 2>&1; then
    echo "Tailscale CLI was not found on this machine."
    if confirm "Install Tailscale now using the official script (https://tailscale.com/install.sh)?" "Y"; then
        install_official_tailscale
    else
        echo "Skipping Tailscale install. Install it from https://tailscale.com/download/linux before using Taildrop."
    fi
fi

# ------------------------------------------------------------------
# 2. Ensure Python GTK4 + Libadwaita bindings are available
# ------------------------------------------------------------------
if ! /usr/bin/python3 -c "import gi; gi.require_version('Gtk', '4.0'); gi.require_version('Adw', '1'); from gi.repository import Gtk, Adw" >/dev/null 2>&1; then
    echo "Python GTK4 / Libadwaita bindings (python3-gi, gir1.2-gtk-4.0, gir1.2-adw-1) are missing."
    if command -v apt-get >/dev/null 2>&1; then
        if confirm "Install GTK4 & Libadwaita packages with apt now?" "Y"; then
            sudo apt-get update
            sudo apt-get install -y python3-gi gir1.2-gtk-4.0 gir1.2-adw-1
        fi
    else
        echo "Please install PyGObject, GTK 4, and Libadwaita using your distro's package manager."
    fi
fi

# ------------------------------------------------------------------
# 3. Connect Tailscale (if needed) and grant Taildrop operator permission
# ------------------------------------------------------------------
if command -v tailscale >/dev/null 2>&1; then
    if ! tailscale status >/dev/null 2>&1; then
        echo "Tailscale does not appear to be connected yet."
        if confirm "Run 'sudo tailscale up' now to sign in?" "Y"; then
            sudo tailscale up
        fi
    fi

    CURRENT_OPERATOR="$(tailscale debug prefs 2>/dev/null | sed -n 's/.*"OperatorUser"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' | head -n 1 || true)"
    if [[ "$CURRENT_OPERATOR" != "${USER}" ]]; then
        echo "Granting '${USER}' permission to send and receive Taildrop files without sudo..."
        sudo tailscale set --operator="${USER}"
    else
        echo "Tailscale operator permission already configured for '${USER}'."
    fi
fi

# ------------------------------------------------------------------
# 4. Install desktop app launcher and icon
# ------------------------------------------------------------------
mkdir -p "${BIN_DIR}" "${APP_DIR}" "${ICON_DIR}"

cat > "${BIN_DIR}/taildrop-gtk" <<EOF
#!/usr/bin/env bash
export PYTHONPATH="${REPO_DIR}/src\${PYTHONPATH:+:\${PYTHONPATH}}"
exec /usr/bin/python3 -m taildrop_gtk "\$@"
EOF
chmod +x "${BIN_DIR}/taildrop-gtk"

cp "${REPO_DIR}/data/taildrop-gtk.svg" "${ICON_DIR}/taildrop-gtk.svg"

sed "s|@EXEC_PATH@|${BIN_DIR}/taildrop-gtk|g" \
    "${REPO_DIR}/data/taildrop-gtk.desktop.in" \
    > "${APP_DIR}/taildrop-gtk.desktop"

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "${APP_DIR}" >/dev/null 2>&1 || true
fi

echo ""
echo "Installed Taildrop desktop app:"
echo "  Launcher: ${BIN_DIR}/taildrop-gtk"
echo "  Desktop:  ${APP_DIR}/taildrop-gtk.desktop"
echo "  Icon:     ${ICON_DIR}/taildrop-gtk.svg"

# ------------------------------------------------------------------
# 5. Optional always-on background receiver service
# ------------------------------------------------------------------
if [[ "$WITH_SERVICE" == false && -t 0 && "$AUTO_YES" == false ]]; then
    if confirm "Also enable background auto-receive (saves incoming files to ~/Downloads even when the app is closed)?" "N"; then
        WITH_SERVICE=true
    fi
fi

if [[ "$WITH_SERVICE" == true ]]; then
    mkdir -p "${SYSTEMD_DIR}"
    cp "${REPO_DIR}/data/taildrop-receive.service" "${SYSTEMD_DIR}/taildrop-receive.service"
    systemctl --user daemon-reload
    systemctl --user enable --now taildrop-receive.service
    echo "Enabled always-on background receiver: taildrop-receive.service (saving to ~/Downloads)"
fi

echo ""
echo "Done! Launch 'Taildrop' from your application menu or run: taildrop-gtk"
