"""Main window."""

from __future__ import annotations

import socket
import time
import uuid

from PySide6.QtCore import QByteArray, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QGuiApplication, QIcon
from PySide6.QtWidgets import (QCheckBox, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMainWindow, QMenu,
                               QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QToolButton,
                               QVBoxLayout, QWidget)

from .. import __version__
from ..config import AppSettings, DestinationConfig, app_data_dir, save_settings
from ..engine import DestStatus, Engine
from ..logutil import memory_handler
from . import theme
from .dest_dialog import DestinationDialog
from .settings_dialog import SettingsDialog


def fmt_duration(seconds: float) -> str:
    seconds = int(max(0, seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def fmt_rate(kbps: float) -> str:
    if kbps <= 0:
        return ""
    return f"{kbps / 1000:.1f} Mbps" if kbps >= 1000 else f"{kbps:.0f} kbps"


def lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "this-PC-IP"


def card() -> tuple[QFrame, QVBoxLayout]:
    f = QFrame()
    f.setObjectName("Card")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(18, 16, 18, 16)
    lay.setSpacing(10)
    return f, lay


class CopyField(QWidget):
    def __init__(self, label: str, value: str = "") -> None:
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        lbl = QLabel(label)
        lbl.setFixedWidth(84)
        lbl.setProperty("muted", True)
        lay.addWidget(lbl)
        self.edit = QLineEdit(value)
        self.edit.setReadOnly(True)
        lay.addWidget(self.edit, 1)
        self.btn = QPushButton("Copy")
        self.btn.setFixedWidth(72)
        self.btn.clicked.connect(self._copy)
        lay.addWidget(self.btn)

    def set_value(self, v: str) -> None:
        if self.edit.text() != v:
            self.edit.setText(v)

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(self.edit.text())
        self.btn.setText("Copied")
        QTimer.singleShot(1200, lambda: self.btn.setText("Copy"))


class DestinationRow(QFrame):
    def __init__(self, win: "MainWindow", dest: DestinationConfig) -> None:
        super().__init__()
        self.win = win
        self.dest_id = dest.id
        self.setObjectName("Row")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(12)

        self.toggle = QCheckBox()
        self.toggle.setToolTip("Go live on this destination when OBS streams")
        self.toggle.toggled.connect(self._toggled)
        lay.addWidget(self.toggle)

        self.badge = QLabel()
        self.badge.setFixedSize(36, 36)
        lay.addWidget(self.badge)

        text = QVBoxLayout()
        text.setSpacing(2)
        self.title = QLabel()
        self.title.setStyleSheet("font-weight: 650; font-size: 10.5pt;")
        self.subtitle = QLabel()
        self.subtitle.setProperty("muted", True)
        text.addWidget(self.title)
        text.addWidget(self.subtitle)
        lay.addLayout(text, 1)

        st = QHBoxLayout()
        st.setSpacing(8)
        self.dot = QLabel()
        self.dot.setFixedSize(10, 10)
        st.addWidget(self.dot)
        self.status = QLabel()
        self.status.setMinimumWidth(230)
        self.status.setMaximumWidth(330)
        self.status.setWordWrap(True)
        st.addWidget(self.status)
        lay.addLayout(st)

        edit = QPushButton("Edit")
        edit.clicked.connect(lambda: self.win.edit_destination(self.dest_id))
        lay.addWidget(edit)
        more = QToolButton()
        more.setText("\u22ef")
        more.setObjectName("Icon")
        more.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(more)
        a = QAction("Update stream key\u2026", menu)
        a.triggered.connect(lambda: self.win.update_key(self.dest_id))
        menu.addAction(a)
        a = QAction("Reconnect now", menu)
        a.triggered.connect(lambda: self.win.engine.reconnect(self.dest_id))
        menu.addAction(a)
        a = QAction("Duplicate", menu)
        a.triggered.connect(lambda: self.win.duplicate_destination(self.dest_id))
        menu.addAction(a)
        menu.addSeparator()
        a = QAction("Remove", menu)
        a.triggered.connect(lambda: self.win.remove_destination(self.dest_id))
        menu.addAction(a)
        more.setMenu(menu)
        lay.addWidget(more)
        self._last_state = None
        self.refresh_config()

    def dest(self) -> DestinationConfig | None:
        return self.win.find_dest(self.dest_id)

    def refresh_config(self) -> None:
        d = self.dest()
        if d is None:
            return
        p = self.win.settings.registry.get(d.platform_id)
        self.badge.setPixmap(theme.badge_pixmap(p.color, p.initial, 36))
        self.title.setText(d.name)
        server = d.server.split("://", 1)[-1].split("/", 1)[0]
        mode = "pass-through" if d.mode != "encode" else self._encode_desc(d)
        self.subtitle.setText(f"{p.name}  \u00b7  {server}  \u00b7  {mode}")
        self.toggle.blockSignals(True)
        self.toggle.setChecked(d.enabled)
        self.toggle.blockSignals(False)
        self.setProperty("off", not d.enabled)
        self.style().unpolish(self)
        self.style().polish(self)

    @staticmethod
    def _encode_desc(d: DestinationConfig) -> str:
        e = d.encode
        res = "source size" if e.resolution == "source" else e.resolution.replace("x", "\u00d7")
        return f"re-encode {res} @ {fmt_rate(e.video_kbps)}"

    def _toggled(self, on: bool) -> None:
        self.win.set_dest_enabled(self.dest_id, on)

    def update_status(self, s: DestStatus) -> None:
        color = theme.STATE_COLORS.get(s.state, theme.GREY)
        if s.state != self._last_state:
            self.dot.setPixmap(theme.dot_pixmap(color))
            self._last_state = s.state
        if s.state == "live":
            parts = ["Live", fmt_duration(time.time() - s.since) if s.since else "", fmt_rate(s.kbps)]
            if s.drops:
                parts.append(f"{s.drops} slow-upload skip{'s' if s.drops != 1 else ''}")
            text = "  \u00b7  ".join(p for p in parts if p)
        elif s.state == "retrying":
            wait = max(0, int(s.retry_at - time.monotonic() + 0.99))
            text = f"Retrying in {wait}s \u2014 {s.message}"
        elif s.state == "connecting":
            text = "Connecting\u2026"
        else:
            text = s.message or s.state.capitalize()
        if self.status.text() != text:
            self.status.setText(text)
        tip = text + (f"\n\nDetails: {s.detail}" if s.detail else "")
        if self.status.toolTip() != tip:
            self.status.setToolTip(tip)
        self.status.setStyleSheet(f"color: {color if s.state in ('live', 'retrying', 'error') else theme.MUTED};")


class MainWindow(QMainWindow):
    def __init__(self, settings: AppSettings, engine: Engine, icon: QIcon | None = None) -> None:
        super().__init__()
        self.settings = settings
        self.engine = engine
        self.rows: dict[str, DestinationRow] = {}
        self._log_counter = 0
        self._quitting = False
        self.setWindowTitle(f"MultiStream {__version__}")
        if icon:
            self.setWindowIcon(icon)
        self.setMinimumSize(860, 620)
        self._build()
        if settings.window_geometry:
            try:
                self.restoreGeometry(QByteArray.fromBase64(settings.window_geometry.encode()))
            except Exception:
                pass
        else:
            self.resize(1000, 760)
        self._rebuild_rows()
        self._refresh_obs_fields()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(500)
        self._tick()

    # ---- layout ------------------------------------------------------------
    def _build(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(14)

        top = QHBoxLayout()
        title = QLabel("MultiStream")
        title.setObjectName("Title")
        top.addWidget(title)
        sub = QLabel("Stream from OBS to every platform at once")
        sub.setProperty("muted", True)
        top.addWidget(sub)
        top.addStretch(1)
        self.relay_btn = QPushButton()
        self.relay_btn.setObjectName("Relay")
        self.relay_btn.setCheckable(True)
        self.relay_btn.setChecked(self.settings.relay_enabled)
        self.relay_btn.toggled.connect(self._relay_toggled)
        self._update_relay_text()
        top.addWidget(self.relay_btn)
        settings_btn = QPushButton("Settings")
        settings_btn.clicked.connect(self.open_settings)
        top.addWidget(settings_btn)
        help_btn = QPushButton("Help")
        help_btn.clicked.connect(self.show_help)
        top.addWidget(help_btn)
        root.addLayout(top)

        # OBS card
        obs_card, ol = card()
        head = QHBoxLayout()
        self.obs_dot = QLabel()
        self.obs_dot.setFixedSize(12, 12)
        head.addWidget(self.obs_dot)
        self.obs_title = QLabel("Starting\u2026")
        self.obs_title.setObjectName("H2")
        head.addWidget(self.obs_title)
        head.addStretch(1)
        self.obs_detail = QLabel()
        self.obs_detail.setProperty("muted", True)
        head.addWidget(self.obs_detail)
        ol.addLayout(head)
        self.obs_warn = QLabel()
        self.obs_warn.setObjectName("Warn")
        self.obs_warn.setWordWrap(True)
        self.obs_warn.hide()
        ol.addWidget(self.obs_warn)
        hint = QLabel("In OBS: Settings \u2192 Stream \u2192 Service: <b>Custom\u2026</b> \u2192 paste these two values, "
                      "then press <b>Start Streaming</b> in OBS. Destinations below go live automatically.")
        hint.setWordWrap(True)
        hint.setProperty("muted", True)
        ol.addWidget(hint)
        self.f_server = CopyField("Server")
        self.f_key = CopyField("Stream key")
        ol.addWidget(self.f_server)
        ol.addWidget(self.f_key)
        root.addWidget(obs_card)

        # Destinations card
        dest_card, dl = card()
        dh = QHBoxLayout()
        lbl = QLabel("Destinations")
        lbl.setObjectName("H2")
        dh.addWidget(lbl)
        self.dest_summary = QLabel()
        self.dest_summary.setProperty("muted", True)
        dh.addWidget(self.dest_summary)
        dh.addStretch(1)
        add = QPushButton("+  Add destination")
        add.setObjectName("Primary")
        add.clicked.connect(self.add_destination)
        dh.addWidget(add)
        dl.addLayout(dh)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        holder = QWidget()
        self.rows_layout = QVBoxLayout(holder)
        self.rows_layout.setContentsMargins(0, 0, 4, 0)
        self.rows_layout.setSpacing(8)
        self.empty = QLabel("No destinations yet.\nClick \u201c+ Add destination\u201d to add Twitch, YouTube, "
                            "Facebook, Instagram, TikTok, X, Kick or any RTMP/SRT server.\n"
                            "Add as many as you like \u2014 including several accounts on the same platform.")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setProperty("muted", True)
        self.empty.setMinimumHeight(140)
        self.rows_layout.addWidget(self.empty)
        self.rows_layout.addStretch(1)
        self.scroll.setWidget(holder)
        dl.addWidget(self.scroll, 1)
        root.addWidget(dest_card, 1)

        # Log
        lh = QHBoxLayout()
        self.log_btn = QToolButton()
        self.log_btn.setText("Show log \u25be")
        self.log_btn.setCheckable(True)
        self.log_btn.toggled.connect(self._toggle_log)
        lh.addWidget(self.log_btn)
        open_logs = QToolButton()
        open_logs.setText("Open log folder")
        open_logs.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(app_data_dir() / "logs"))))
        lh.addWidget(open_logs)
        lh.addStretch(1)
        ver = QLabel(f"v{__version__}")
        ver.setProperty("muted", True)
        lh.addWidget(ver)
        root.addLayout(lh)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(3000)
        self.log_view.setMinimumHeight(160)
        self.log_view.setStyleSheet("font-family: Consolas, 'Cascadia Mono', monospace; font-size: 9pt;")
        self.log_view.hide()
        root.addWidget(self.log_view)

    # ---- helpers -------------------------------------------------------------
    def find_dest(self, dest_id: str) -> DestinationConfig | None:
        return next((d for d in self.settings.destinations if d.id == dest_id), None)

    def save(self) -> None:
        try:
            save_settings(self.settings)
        except OSError as exc:
            QMessageBox.warning(self, "Couldn't save settings", str(exc))

    def _sync(self) -> None:
        self.engine.sync_destinations(self.settings.destinations)
        self.save()

    def _rebuild_rows(self) -> None:
        wanted = [d.id for d in self.settings.destinations]
        for did in list(self.rows):
            if did not in wanted:
                row = self.rows.pop(did)
                row.setParent(None)
                row.deleteLater()
        for i, d in enumerate(self.settings.destinations):
            row = self.rows.get(d.id)
            if row is None:
                row = DestinationRow(self, d)
                self.rows[d.id] = row
            else:
                row.refresh_config()
            self.rows_layout.insertWidget(i, row)
        self.empty.setVisible(not self.settings.destinations)

    def _refresh_obs_fields(self) -> None:
        host = lan_ip() if self.settings.allow_lan else "127.0.0.1"
        self.f_server.set_value(f"rtmp://{host}:{self.settings.port}/live")
        self.f_key.set_value(self.settings.ingest_key)

    def _update_relay_text(self) -> None:
        on = self.relay_btn.isChecked()
        self.relay_btn.setText("\u25cf  Auto go-live: ON" if on else "\u275a\u275a  Paused (not sending)")
        self.relay_btn.setToolTip(
            "ON: destinations go live whenever OBS streams.\nPaused: nothing is sent to any destination."
            if on else "Click to resume sending to your destinations.")

    # ---- actions -------------------------------------------------------------
    def _relay_toggled(self, on: bool) -> None:
        if not on and self.engine.any_live():
            r = QMessageBox.question(self, "Pause all destinations?",
                                     "This stops the stream on every destination. OBS keeps running.")
            if r != QMessageBox.Yes:
                self.relay_btn.blockSignals(True)
                self.relay_btn.setChecked(True)
                self.relay_btn.blockSignals(False)
                return
        self.settings.relay_enabled = on
        self.engine.set_relay_enabled(on)
        self._update_relay_text()
        self.save()

    def add_destination(self) -> None:
        dlg = DestinationDialog(self, self.settings.registry, [d.name for d in self.settings.destinations])
        if dlg.exec() == DestinationDialog.Accepted:
            self.settings.destinations.append(dlg.result_destination())
            self._sync()
            self._rebuild_rows()

    def edit_destination(self, dest_id: str) -> None:
        d = self.find_dest(dest_id)
        if d is None:
            return
        live = self.engine.dest_status(dest_id).state in ("live", "connecting")
        dlg = DestinationDialog(self, self.settings.registry, [x.name for x in self.settings.destinations], d)
        if dlg.exec() != DestinationDialog.Accepted:
            return
        new = dlg.result_destination()
        changes_stream = (d.server, d.key, d.mode, d.encode) != (new.server, new.key, new.mode, new.encode)
        if live and changes_stream:
            r = QMessageBox.question(self, "Apply now?",
                                     f"\u201c{d.name}\u201d is live. Applying these changes reconnects it "
                                     f"(a few seconds of interruption on that platform only). Continue?")
            if r != QMessageBox.Yes:
                return
        idx = self.settings.destinations.index(d)
        self.settings.destinations[idx] = new
        self._sync()
        self._rebuild_rows()

    def update_key(self, dest_id: str) -> None:
        d = self.find_dest(dest_id)
        if d is None:
            return
        clip = (QGuiApplication.clipboard().text() or "").strip()
        suggestion = clip if clip and " " not in clip and "://" not in clip and len(clip) < 300 else ""
        key, ok = QInputDialog.getText(self, f"New stream key for {d.name}",
                                       "Paste the new stream key:", QLineEdit.Password, suggestion)
        key = (key or "").strip()
        if not ok or not key:
            return
        if any(c.isspace() for c in key) or "://" in key:
            QMessageBox.warning(self, "Check the stream key", "That doesn't look like a stream key.")
            return
        new = d.copy()
        new.key = key
        self.settings.destinations[self.settings.destinations.index(d)] = new
        self._sync()
        self._rebuild_rows()

    def duplicate_destination(self, dest_id: str) -> None:
        d = self.find_dest(dest_id)
        if d is None:
            return
        c = d.copy()
        c.id = uuid.uuid4().hex
        names = {x.name for x in self.settings.destinations}
        n = 2
        while f"{d.name} ({n})" in names:
            n += 1
        c.name = f"{d.name} ({n})"
        c.enabled = False
        c.key = ""
        self.settings.destinations.insert(self.settings.destinations.index(d) + 1, c)
        self._sync()
        self._rebuild_rows()
        self.edit_destination(c.id)

    def remove_destination(self, dest_id: str) -> None:
        d = self.find_dest(dest_id)
        if d is None:
            return
        live = self.engine.dest_status(dest_id).state == "live"
        msg = f"Remove \u201c{d.name}\u201d?" + (" It is live right now and will stop." if live else "")
        if QMessageBox.question(self, "Remove destination", msg) != QMessageBox.Yes:
            return
        self.settings.destinations.remove(d)
        self._sync()
        self._rebuild_rows()

    def set_dest_enabled(self, dest_id: str, on: bool) -> None:
        d = self.find_dest(dest_id)
        if d is None:
            return
        d.enabled = on
        self._sync()
        row = self.rows.get(dest_id)
        if row:
            row.refresh_config()

    def open_settings(self) -> None:
        used = {d.platform_id for d in self.settings.destinations}
        dlg = SettingsDialog(self, self.settings, used)
        if dlg.exec() != SettingsDialog.Accepted:
            return
        for pid in dlg.removed_services:
            self.settings.registry.remove_custom(pid)
        changed = (dlg.result_port, dlg.result_key, dlg.result_lan) != (
            self.settings.port, self.settings.ingest_key, self.settings.allow_lan)
        if changed and self.engine.ingest is not None and self.engine.ingest.live:
            r = QMessageBox.question(self, "OBS is streaming",
                                     "Changing the OBS connection disconnects OBS and stops all destinations. "
                                     "You'll need to update OBS with the new values. Continue?")
            if r != QMessageBox.Yes:
                self.save()
                return
        self.settings.port, self.settings.ingest_key, self.settings.allow_lan = (
            dlg.result_port, dlg.result_key, dlg.result_lan)
        if changed:
            self.engine.reconfigure_ingest(self.settings.port, self.settings.ingest_key, self.settings.allow_lan)
            QMessageBox.information(self, "Update OBS",
                                    "Copy the new Server and Stream key into OBS \u2192 Settings \u2192 Stream.")
        self._refresh_obs_fields()
        self.save()
        self._rebuild_rows()

    def show_help(self) -> None:
        QMessageBox.information(self, "How to use MultiStream", (
            "1.  In OBS open Settings \u2192 Stream.\n"
            "     Service: Custom\u2026\n"
            "     Server and Stream Key: copy them from the top of this window.\n\n"
            "2.  Here, click \u201c+ Add destination\u201d for every channel you want to stream to. "
            "You can add several accounts of the same platform.\n\n"
            "3.  Press Start Streaming in OBS. Every switched-on destination goes live. "
            "Stop Streaming in OBS ends them all.\n\n"
            "Tips\n"
            "\u2022  Use the switch on a destination to include/exclude it \u2014 even while live.\n"
            "\u2022  Set OBS to H.264 video and AAC audio, CBR, keyframe interval 2 s \u2014 that works everywhere.\n"
            "\u2022  Your upload speed must handle OBS's bitrate \u00d7 the number of pass-through destinations.\n"
            "\u2022  Instagram and TikTok give a new key every time you go live: Edit \u2192 Paste.\n"
            "\u2022  Keep MultiStream open while streaming."))

    def _toggle_log(self, on: bool) -> None:
        self.log_view.setVisible(on)
        self.log_btn.setText("Hide log \u25b4" if on else "Show log \u25be")

    # ---- periodic refresh ----------------------------------------------------
    def _tick(self) -> None:
        st = self.engine.ingest_status()
        color = {"live": theme.GREEN, "waiting": theme.GREY, "error": theme.RED}.get(st.state, theme.GREY)
        self.obs_dot.setPixmap(theme.dot_pixmap(color, 12))
        if st.state == "live":
            self.obs_title.setText("Receiving from OBS")
            bits = [st.info.describe(), fmt_rate(st.kbps),
                    fmt_duration(time.time() - st.since) if st.since else ""]
            self.obs_detail.setText("   \u00b7   ".join(b for b in bits if b))
        elif st.state == "error":
            self.obs_title.setText("Problem")
            self.obs_detail.setText("")
        else:
            self.obs_title.setText(st.message or "Waiting for OBS to start streaming\u2026")
            self.obs_detail.setText("")
        warn = st.message if st.state == "error" else st.warning
        self.obs_warn.setText(warn)
        self.obs_warn.setObjectName("Error" if st.state == "error" else "Warn")
        self.obs_warn.style().unpolish(self.obs_warn)
        self.obs_warn.style().polish(self.obs_warn)
        self.obs_warn.setVisible(bool(warn))

        live = 0
        on = 0
        for d in self.settings.destinations:
            row = self.rows.get(d.id)
            s = self.engine.dest_status(d.id)
            if row:
                row.update_status(s)
            live += s.state == "live"
            on += d.enabled
        total = len(self.settings.destinations)
        self.dest_summary.setText(f"   {live} live  \u00b7  {on} of {total} switched on" if total else "")

        lines, self._log_counter = memory_handler.since(self._log_counter)
        if lines:
            self.log_view.appendPlainText("\n".join(lines))

    # ---- close ---------------------------------------------------------------
    def closeEvent(self, event) -> None:
        if not self._quitting:
            live = sum(self.engine.dest_status(d.id).state == "live" for d in self.settings.destinations)
            if live:
                r = QMessageBox.question(self, "Quit MultiStream?",
                                         f"You are live on {live} destination{'s' if live != 1 else ''}. "
                                         f"Quitting ends the stream on all of them.")
                if r != QMessageBox.Yes:
                    event.ignore()
                    return
        self._quitting = True
        self.timer.stop()
        self.settings.window_geometry = bytes(self.saveGeometry().toBase64()).decode()
        self.save()
        event.accept()
