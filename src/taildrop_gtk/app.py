"""GTK4 + Libadwaita desktop GUI for Tailscale & Taildrop."""

from __future__ import annotations

import threading
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from taildrop_gtk import APP_ID, APP_NAME
from taildrop_gtk.receiver import ReceivedFile, TaildropReceiver
from taildrop_gtk.tailscale import (
    Device,
    SendResult,
    TailscaleError,
    TailscaleStatus,
    get_status,
    send_files,
)

CSS = b"""
.drop-zone {
    border: 2px dashed alpha(@accent_color, 0.55);
    border-radius: 14px;
    background-color: alpha(@accent_bg_color, 0.06);
    padding: 28px 20px;
    transition: background-color 150ms ease, border-color 150ms ease;
}

.drop-zone-active {
    border-color: @accent_color;
    background-color: alpha(@accent_bg_color, 0.18);
}

.status-pill {
    border-radius: 999px;
    padding: 2px 10px;
    font-size: 0.8em;
    font-weight: 700;
}

.status-online {
    background-color: alpha(@success_bg_color, 0.2);
    color: @success_color;
}

.status-offline {
    background-color: alpha(@window_fg_color, 0.1);
    color: alpha(@window_fg_color, 0.65);
}

.device-row-selected {
    background-color: alpha(@accent_bg_color, 0.12);
}

.mono-ip {
    font-family: monospace;
    font-size: 0.92em;
}
"""


def _os_icon_name(os_name: str) -> str:
    lower = (os_name or "").lower()
    if lower in {"ios", "android"}:
        return "phone-symbolic"
    return "computer-symbolic"


class TaildropWindow(Adw.ApplicationWindow):
    """Main application window."""

    def __init__(self, app: Adw.Application) -> None:
        super().__init__(application=app, title=APP_NAME)
        self.set_default_size(580, 740)
        self.set_size_request(440, 560)

        self._devices: list[Device] = []
        self._selected_target: str | None = None
        self._sending = False
        self._receive_dir = Path.home() / "Downloads"
        self._received_rows: list[Gtk.Widget] = []

        self._receiver = TaildropReceiver(
            target_dir=self._receive_dir,
            on_received=self._on_file_received_bg,
            on_error=self._on_receiver_error_bg,
            on_state_change=self._on_receiver_state_bg,
        )

        self._build_ui()
        self.refresh_status()

        # Start auto-receive on launch
        self._start_receiver()

        # Refresh device online/offline status every 15 seconds
        self._refresh_timer_id = GLib.timeout_add_seconds(15, self._on_periodic_refresh)

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        self._toast_overlay = Adw.ToastOverlay()
        self.set_content(self._toast_overlay)

        toolbar_view = Adw.ToolbarView()
        self._toast_overlay.set_child(toolbar_view)

        # Header bar
        header = Adw.HeaderBar()
        self._window_title = Adw.WindowTitle(title=APP_NAME, subtitle="Tailscale File Transfer")
        header.set_title_widget(self._window_title)

        self._refresh_btn = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
        self._refresh_btn.set_tooltip_text("Refresh devices and IP")
        self._refresh_btn.connect("clicked", lambda *_: self.refresh_status(show_toast=True))
        header.pack_end(self._refresh_btn)

        toolbar_view.add_top_bar(header)

        # Scrollable clamped content
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        toolbar_view.set_content(scrolled)

        clamp = Adw.Clamp(maximum_size=620, tightening_threshold=460)
        clamp.set_margin_top(16)
        clamp.set_margin_bottom(24)
        clamp.set_margin_start(16)
        clamp.set_margin_end(16)
        scrolled.set_child(clamp)

        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
        clamp.set_child(main_box)

        # Error banner (hidden unless needed)
        self._error_banner = Adw.Banner()
        self._error_banner.set_revealed(False)
        main_box.append(self._error_banner)

        # 1. This Device group
        self._self_group = Adw.PreferencesGroup(title="This Device")
        self._self_row = Adw.ActionRow(title="Loading…", subtitle="Checking Tailscale status")
        self._self_row.add_prefix(Gtk.Image.new_from_icon_name("computer-symbolic"))

        self._self_pill = Gtk.Label(label="Checking")
        self._self_pill.add_css_class("status-pill")
        self._self_pill.add_css_class("status-offline")
        self._self_pill.set_valign(Gtk.Align.CENTER)
        self._self_row.add_suffix(self._self_pill)

        self._self_copy_btn = Gtk.Button.new_from_icon_name("edit-copy-symbolic")
        self._self_copy_btn.add_css_class("flat")
        self._self_copy_btn.set_valign(Gtk.Align.CENTER)
        self._self_copy_btn.set_tooltip_text("Copy Tailscale IP")
        self._self_copy_btn.set_sensitive(False)
        self._self_copy_btn.connect("clicked", self._on_copy_self_ip)
        self._self_row.add_suffix(self._self_copy_btn)

        self._self_group.add(self._self_row)
        main_box.append(self._self_group)

        # 2. Devices group
        self._devices_group = Adw.PreferencesGroup(
            title="Devices",
            description="Select a device to send files to",
        )
        self._devices_listbox = Gtk.ListBox()
        self._devices_listbox.add_css_class("boxed-list")
        self._devices_listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self._devices_listbox.connect("row-selected", self._on_device_row_selected)
        self._devices_group.add(self._devices_listbox)
        main_box.append(self._devices_group)

        # 3. Drop zone group
        send_group = Adw.PreferencesGroup(title="Send Files")

        self._drop_zone = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self._drop_zone.add_css_class("drop-zone")
        self._drop_zone.set_halign(Gtk.Align.FILL)

        drop_icon = Gtk.Image.new_from_icon_name("document-send-symbolic")
        drop_icon.set_pixel_size(36)
        self._drop_zone.append(drop_icon)

        self._drop_title = Gtk.Label(label="Select a device above, then drop files here")
        self._drop_title.add_css_class("title-4")
        self._drop_title.set_wrap(True)
        self._drop_title.set_justify(Gtk.Justification.CENTER)
        self._drop_zone.append(self._drop_title)

        self._drop_subtitle = Gtk.Label(label="Drag files from Files or click below to browse")
        self._drop_subtitle.add_css_class("dim-label")
        self._drop_subtitle.set_wrap(True)
        self._drop_subtitle.set_justify(Gtk.Justification.CENTER)
        self._drop_zone.append(self._drop_subtitle)

        btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        btn_box.set_halign(Gtk.Align.CENTER)
        btn_box.set_margin_top(6)

        self._spinner = Gtk.Spinner()
        self._spinner.set_visible(False)
        btn_box.append(self._spinner)

        self._choose_btn = Gtk.Button(label="Choose Files…")
        self._choose_btn.add_css_class("suggested-action")
        self._choose_btn.add_css_class("pill")
        self._choose_btn.set_sensitive(False)
        self._choose_btn.connect("clicked", self._on_choose_files_clicked)
        btn_box.append(self._choose_btn)

        self._drop_zone.append(btn_box)

        # Wire GTK4 drag-and-drop onto the drop zone
        drop_target = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop_target.connect("enter", self._on_drag_enter)
        drop_target.connect("leave", self._on_drag_leave)
        drop_target.connect("drop", self._on_files_dropped)
        self._drop_zone.add_controller(drop_target)

        send_group.add(self._drop_zone)
        main_box.append(send_group)

        # 4. Auto-receive group
        self._receive_group = Adw.PreferencesGroup(
            title="Incoming Files",
            description="Automatically save files sent from other devices",
        )

        self._auto_receive_row = Adw.SwitchRow(
            title="Auto-receive files",
            subtitle="Listening in background while app is open",
        )
        self._auto_receive_row.set_active(True)
        self._auto_receive_row.connect("notify::active", self._on_auto_receive_toggled)
        self._receive_group.add(self._auto_receive_row)

        self._folder_row = Adw.ActionRow(
            title="Save folder",
            subtitle=str(self._receive_dir),
        )
        self._folder_row.add_prefix(Gtk.Image.new_from_icon_name("folder-download-symbolic"))

        open_folder_btn = Gtk.Button(label="Open")
        open_folder_btn.set_valign(Gtk.Align.CENTER)
        open_folder_btn.connect("clicked", self._on_open_receive_folder)
        self._folder_row.add_suffix(open_folder_btn)

        change_folder_btn = Gtk.Button(label="Change…")
        change_folder_btn.set_valign(Gtk.Align.CENTER)
        change_folder_btn.connect("clicked", self._on_change_receive_folder)
        self._folder_row.add_suffix(change_folder_btn)

        self._receive_group.add(self._folder_row)
        main_box.append(self._receive_group)

        # Recent received files list (hidden until a file arrives)
        self._received_group = Adw.PreferencesGroup(title="Received This Session")
        self._received_group.set_visible(False)
        main_box.append(self._received_group)

    # ------------------------------------------------------------------
    # Status loading & device list
    # ------------------------------------------------------------------
    def _on_periodic_refresh(self) -> bool:
        if not self._sending:
            self.refresh_status(show_toast=False)
        return True

    def refresh_status(self, show_toast: bool = False) -> None:
        self._refresh_btn.set_sensitive(False)

        def worker() -> None:
            try:
                status = get_status()
                GLib.idle_add(self._apply_status, status, show_toast)
            except TailscaleError as exc:
                GLib.idle_add(self._apply_status_error, str(exc))

        threading.Thread(target=worker, daemon=True, name="tailscale-status").start()

    def _apply_status_error(self, message: str) -> bool:
        self._refresh_btn.set_sensitive(True)
        self._error_banner.set_title(message)
        self._error_banner.set_revealed(True)
        self._self_row.set_title("Tailscale unavailable")
        self._self_row.set_subtitle(message)
        self._set_pill(self._self_pill, "Offline", online=False)
        return False

    def _apply_status(self, status: TailscaleStatus, show_toast: bool) -> bool:
        self._refresh_btn.set_sensitive(True)
        self._error_banner.set_revealed(False)

        if status.tailnet_name:
            self._window_title.set_subtitle(status.tailnet_name)

        # Update This Device card
        self._self_device = status.self_device
        if status.self_device:
            me = status.self_device
            self._self_row.set_title(me.name)
            ip_text = me.ipv4 or "No IPv4 assigned"
            self._self_row.set_subtitle(ip_text)
            self._self_copy_btn.set_sensitive(bool(me.ipv4))
            self._set_pill(
                self._self_pill,
                "Connected" if status.is_connected else status.backend_state,
                online=status.is_connected,
            )

        # Rebuild peers list
        self._devices = list(status.peers)
        self._populate_devices()

        if show_toast:
            self._toast("Device list refreshed")
        return False

    def _populate_devices(self) -> None:
        while True:
            child = self._devices_listbox.get_first_child()
            if child is None:
                break
            self._devices_listbox.remove(child)

        if not self._devices:
            empty_row = Adw.ActionRow(
                title="No other devices found",
                subtitle="Sign in to Tailscale on another device to send files.",
            )
            empty_row.set_activatable(False)
            self._devices_listbox.append(empty_row)
            self._selected_target = None
            self._update_drop_zone_labels()
            return

        # Keep existing selection if still present; otherwise pick first online peer
        valid_names = {d.target_name for d in self._devices}
        if self._selected_target not in valid_names:
            online_peers = [d for d in self._devices if d.online]
            self._selected_target = (online_peers[0] if online_peers else self._devices[0]).target_name

        row_to_select: Gtk.ListBoxRow | None = None

        for device in self._devices:
            row = Adw.ActionRow(
                title=device.name,
                subtitle=f"{device.ipv4 or 'No IP'}  •  {device.os_name or 'Unknown OS'}",
            )
            row.device = device  # type: ignore[attr-defined]
            row.add_prefix(Gtk.Image.new_from_icon_name(_os_icon_name(device.os_name)))

            pill = Gtk.Label(label="Online" if device.online else "Offline")
            pill.add_css_class("status-pill")
            pill.add_css_class("status-online" if device.online else "status-offline")
            pill.set_valign(Gtk.Align.CENTER)
            row.add_suffix(pill)

            copy_btn = Gtk.Button.new_from_icon_name("edit-copy-symbolic")
            copy_btn.add_css_class("flat")
            copy_btn.set_valign(Gtk.Align.CENTER)
            copy_btn.set_tooltip_text(f"Copy {device.name} IP")
            copy_btn.set_sensitive(bool(device.ipv4))
            copy_btn.connect("clicked", lambda _b, ip=device.ipv4, n=device.name: self._copy_ip(ip, n))
            row.add_suffix(copy_btn)

            self._devices_listbox.append(row)
            if device.target_name == self._selected_target:
                row_to_select = row

        if row_to_select is not None:
            self._devices_listbox.select_row(row_to_select)

        self._update_drop_zone_labels()

    def _on_device_row_selected(self, _listbox: Gtk.ListBox, row: Gtk.ListBoxRow | None) -> None:
        if row is not None and hasattr(row, "device"):
            device: Device = row.device  # type: ignore[attr-defined]
            self._selected_target = device.target_name
        else:
            self._selected_target = None
        self._update_drop_zone_labels()

    def _update_drop_zone_labels(self) -> None:
        if self._sending:
            return
        if self._selected_target:
            device = next((d for d in self._devices if d.target_name == self._selected_target), None)
            state_note = ""
            if device and not device.online:
                state_note = " (currently offline — Taildrop will queue or fail if unreachable)"
            self._drop_title.set_label(f"Drop files here to send to {self._selected_target}")
            self._drop_subtitle.set_label(f"Drag from Files or click below to browse{state_note}")
            self._choose_btn.set_sensitive(True)
        else:
            self._drop_title.set_label("Select a device above, then drop files here")
            self._drop_subtitle.set_label("No target device selected")
            self._choose_btn.set_sensitive(False)

    # ------------------------------------------------------------------
    # Sending files (drag-and-drop & file chooser)
    # ------------------------------------------------------------------
    def _on_drag_enter(self, *_args) -> Gdk.DragAction:
        self._drop_zone.add_css_class("drop-zone-active")
        return Gdk.DragAction.COPY

    def _on_drag_leave(self, *_args) -> None:
        self._drop_zone.remove_css_class("drop-zone-active")

    def _on_files_dropped(self, _target: Gtk.DropTarget, value: Gdk.FileList, _x: float, _y: float) -> bool:
        self._drop_zone.remove_css_class("drop-zone-active")
        if not self._selected_target:
            self._toast("Select a target device first")
            return False

        paths: list[Path] = []
        for gfile in value.get_files():
            local_path = gfile.get_path()
            if local_path:
                paths.append(Path(local_path))

        if not paths:
            self._toast("Could not read dropped file paths")
            return False

        self._send_paths(paths)
        return True

    def _on_choose_files_clicked(self, *_args) -> None:
        if not self._selected_target:
            self._toast("Select a target device first")
            return
        dialog = Gtk.FileDialog(title=f"Send files to {self._selected_target}")
        dialog.open_multiple(self, None, self._on_file_dialog_done)

    def _on_file_dialog_done(self, dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
        try:
            files = dialog.open_multiple_finish(result)
        except GLib.Error:
            return

        paths: list[Path] = []
        for idx in range(files.get_n_items()):
            gfile = files.get_item(idx)
            if isinstance(gfile, Gio.File):
                local_path = gfile.get_path()
                if local_path:
                    paths.append(Path(local_path))

        if paths:
            self._send_paths(paths)

    def _send_paths(self, paths: list[Path]) -> None:
        if self._sending or not self._selected_target:
            return

        target = self._selected_target
        self._sending = True
        self._choose_btn.set_sensitive(False)
        self._spinner.set_visible(True)
        self._spinner.start()
        label = paths[0].name if len(paths) == 1 else f"{len(paths)} files"
        self._drop_title.set_label(f"Sending {label} to {target}…")
        self._drop_subtitle.set_label("Please wait while Taildrop transfers your file")

        def worker() -> None:
            res = send_files(paths, target)
            GLib.idle_add(self._on_send_complete, res)

        threading.Thread(target=worker, daemon=True, name="taildrop-send").start()

    def _on_send_complete(self, result: SendResult) -> bool:
        self._sending = False
        self._spinner.stop()
        self._spinner.set_visible(False)
        self._update_drop_zone_labels()
        self._toast(result.message)
        if not result.ok:
            self._error_banner.set_title(result.message.replace("\n", " — "))
            self._error_banner.set_revealed(True)
        else:
            self._error_banner.set_revealed(False)
        return False

    # ------------------------------------------------------------------
    # Auto-receive management
    # ------------------------------------------------------------------
    def _start_receiver(self) -> None:
        try:
            self._receiver.start(self._receive_dir)
        except TailscaleError as exc:
            self._auto_receive_row.set_active(False)
            self._toast(str(exc))

    def _on_auto_receive_toggled(self, switch_row: Adw.SwitchRow, _param) -> None:
        if switch_row.get_active():
            self._start_receiver()
        else:
            self._receiver.stop()

    def _on_receiver_state_bg(self, running: bool) -> None:
        def update() -> bool:
            if running:
                self._auto_receive_row.set_subtitle(f"Listening — saving into {self._receive_dir}")
            else:
                self._auto_receive_row.set_subtitle("Paused — incoming files stay in Tailscale inbox")
            return False

        GLib.idle_add(update)

    def _on_file_received_bg(self, item: ReceivedFile) -> None:
        GLib.idle_add(self._add_received_row, item)

    def _add_received_row(self, item: ReceivedFile) -> bool:
        self._received_group.set_visible(True)
        row = Adw.ActionRow(
            title=item.filename,
            subtitle=f"Saved to {item.path.parent} at {item.received_at}",
        )
        row.add_prefix(Gtk.Image.new_from_icon_name("emblem-ok-symbolic"))

        open_btn = Gtk.Button(label="Open")
        open_btn.set_valign(Gtk.Align.CENTER)
        open_btn.connect("clicked", lambda *_: self._open_path(item.path))
        row.add_suffix(open_btn)

        self._received_group.add(row)
        self._received_rows.append(row)
        self._toast(f"Received {item.filename}")
        return False

    def _on_receiver_error_bg(self, message: str) -> None:
        def update() -> bool:
            self._auto_receive_row.set_active(False)
            self._error_banner.set_title(message.replace("\n", " — "))
            self._error_banner.set_revealed(True)
            self._toast("Auto-receive stopped due to an error")
            return False

        GLib.idle_add(update)

    def _on_open_receive_folder(self, *_args) -> None:
        self._open_path(self._receive_dir)

    def _on_change_receive_folder(self, *_args) -> None:
        dialog = Gtk.FileDialog(title="Choose folder for incoming Taildrop files")
        dialog.select_folder(self, None, self._on_folder_selected)

    def _on_folder_selected(self, dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
        try:
            folder = dialog.select_folder_finish(result)
        except GLib.Error:
            return
        local_path = folder.get_path()
        if local_path:
            self._receive_dir = Path(local_path)
            self._folder_row.set_subtitle(str(self._receive_dir))
            if self._auto_receive_row.get_active():
                self._start_receiver()
            self._toast(f"Incoming files will save to {self._receive_dir}")

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _on_copy_self_ip(self, *_args) -> None:
        if getattr(self, "_self_device", None) and self._self_device.ipv4:
            self._copy_ip(self._self_device.ipv4, self._self_device.name)

    def _copy_ip(self, ip: str, name: str) -> None:
        display = Gdk.Display.get_default()
        if display is not None:
            display.get_clipboard().set(ip)
            self._toast(f"Copied {name} IP: {ip}")

    def _open_path(self, path: Path) -> None:
        try:
            Gio.AppInfo.launch_default_for_uri(path.as_uri(), None)
        except GLib.Error as exc:
            self._toast(f"Could not open {path.name}: {exc.message}")

    def _set_pill(self, label: Gtk.Label, text: str, *, online: bool) -> None:
        label.set_label(text)
        label.remove_css_class("status-online")
        label.remove_css_class("status-offline")
        label.add_css_class("status-online" if online else "status-offline")

    def _toast(self, message: str) -> None:
        self._toast_overlay.add_toast(Adw.Toast(title=message, timeout=3))

    def shutdown(self) -> None:
        if getattr(self, "_refresh_timer_id", None):
            GLib.source_remove(self._refresh_timer_id)
            self._refresh_timer_id = None
        self._receiver.stop()


class TaildropApp(Adw.Application):
    """GTK4/Libadwaita application wrapper."""

    def __init__(self) -> None:
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self._window: TaildropWindow | None = None

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        display = Gdk.Display.get_default()
        if display is not None:
            Gtk.StyleContext.add_provider_for_display(
                display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

    def do_activate(self) -> None:
        if self._window is None:
            self._window = TaildropWindow(self)
        self._window.present()

    def do_shutdown(self) -> None:
        if self._window is not None:
            self._window.shutdown()
        Adw.Application.do_shutdown(self)


def run() -> int:
    app = TaildropApp()
    return app.run(None)
