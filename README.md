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

- Linux desktop (Ubuntu/GNOME, Fedora, Arch, etc.) with **Python 3.10+**, **GTK 4**, and **Libadwaita 1** (`python3-gi`, `gir1.2-gtk-4.0`, `gir1.2-adw-1` — preinstalled on modern Ubuntu/GNOME).
- **Tailscale** — if it isn't installed yet, `./install.sh` will offer to install it and sign you in automatically.

## Install

```bash
git clone https://github.com/imranfakhrul/tailscale-gui-linux.git
cd tailscale-gui-linux
./install.sh
```

`./install.sh` automatically checks and sets up everything you need:
1. Installs **Tailscale CLI** via the official `tailscale.com/install.sh` script if missing (and offers to replace the sandboxed Snap version if detected).
2. Checks for **GTK4 / Libadwaita** Python bindings (and offers to install them via `apt` on Debian/Ubuntu if missing).
3. Connects Tailscale (`sudo tailscale up`) if you aren't signed in yet.
4. Grants your user Taildrop permission (`sudo tailscale set --operator=$USER`) so sending and receiving files works without `sudo`.
5. Installs the launcher (`~/.local/bin/taildrop-gtk`), icon, and App Menu entry (`~/.local/share/applications/taildrop-gtk.desktop`).

Open **Taildrop** from your desktop application menu, or run `taildrop-gtk` from a terminal.

### Optional: Receive files even when the app is closed

Pass `--with-service` (or answer `y` when prompted during `./install.sh`):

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
