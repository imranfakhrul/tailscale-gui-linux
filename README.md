# Taildrop GTK

A clean, native **GTK4 + Libadwaita** desktop app for Linux that shows your Tailscale IP and connected devices, lets you **drag-and-drop or browse files** to send over Taildrop, and **automatically receives incoming files** into your Downloads folder.

Zero third-party servers, zero Python dependencies beyond Ubuntu/GNOME's built-in PyGObject + GTK4 + Libadwaita.

## Screenshots

| Devices & Drag-and-Drop Send | Auto-Receive & Save Folder |
| :---: | :---: |
| ![Taildrop GTK main window](docs/screenshots/overview.png) | ![Taildrop GTK incoming files](docs/screenshots/incoming.png) |

## Features

- **This Device card:** Shows your machine name, connection status, and Tailscale IPv4 with one-click copy.
- **Connected Devices list:** Lists every device on your tailnet (online first) with OS icon, Tailscale IP, copy button, and one-click target selection.
- **Drag-and-drop file sending:** Drag one or multiple files directly from your file manager onto the drop zone, or click **Choose Files…**.
- **Automatic receiving:** Listens for incoming Taildrop files (`tailscale file get --loop --conflict=rename`) and saves them into `~/Downloads` (or any folder you pick), showing received files with an **Open** button.
- **Always-on mode (optional):** Includes a `systemd` user service so incoming files land in `~/Downloads` even when the GUI window is closed.

## Requirements

- Linux desktop with **Python 3.10+**, **GTK 4**, and **Libadwaita 1** (`python3-gi`, `gir1.2-gtk-4.0`, `gir1.2-adw-1` — preinstalled on modern Ubuntu/GNOME).
- **Tailscale** installed and signed in (`tailscale status` works).
- Operator permission set once so Taildrop works without `sudo`:

```bash
sudo tailscale set --operator=$USER
```

## Install

```bash
git clone https://github.com/imranfakhrul/tailscale-gui-linux.git
cd tailscale-gui-linux
./install.sh
```

This installs:
- `~/.local/bin/taildrop-gtk` (CLI launcher)
- `~/.local/share/applications/taildrop-gtk.desktop` (App Menu launcher)
- `~/.local/share/icons/hicolor/scalable/apps/taildrop-gtk.svg` (App icon)

Open **Taildrop** from your desktop application menu, or run `taildrop-gtk` from a terminal.

### Optional: Receive files even when the app is closed

```bash
./install.sh --with-service
```

This enables `taildrop-receive.service` under your user `systemd`, saving incoming files into `~/Downloads` automatically on login.

> **Note:** If you enable the `systemd` background service, you can switch off the in-app **Auto-receive files** toggle so only one listener runs at a time.

## Uninstall

```bash
./uninstall.sh
```

## Development & Tests

Run directly from source without installing:

```bash
PYTHONPATH=src python3 -m taildrop_gtk
```

Run the unit tests:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## License

MIT — see [LICENSE](LICENSE).
