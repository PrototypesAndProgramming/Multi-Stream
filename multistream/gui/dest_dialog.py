"""Add / edit destination dialog."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QFrame, QGroupBox, QHBoxLayout, QLabel, QLayout, QLineEdit, QMenu, QMessageBox,
                               QPushButton, QRadioButton, QSpinBox, QToolButton, QVBoxLayout, QWidget)

from ..config import (ENCODERS, FIT_MODES, DestinationConfig, EncodeSettings, is_rtmp, validate_server)
from ..platforms import CUSTOM_ID, Platform, PlatformRegistry
from .theme import badge_icon

RESOLUTIONS = [
    ("source", "Same as OBS"),
    ("1920x1080", "1920 \u00d7 1080  (landscape 1080p)"),
    ("1280x720", "1280 \u00d7 720  (landscape 720p)"),
    ("1080x1920", "1080 \u00d7 1920  (vertical 1080p)"),
    ("720x1280", "720 \u00d7 1280  (vertical 720p)"),
    ("custom", "Custom\u2026"),
]
FPS_CHOICES = [(0, "Same as OBS"), (30, "30 fps"), (60, "60 fps")]
AUDIO_CHOICES = [96, 128, 160, 192, 256, 320]


class DestinationDialog(QDialog):
    def __init__(self, parent, registry: PlatformRegistry, existing_names: list[str],
                 dest: DestinationConfig | None = None) -> None:
        super().__init__(parent)
        self.registry = registry
        self.existing_names = [n for n in existing_names if not dest or n != dest.name]
        self.is_new = dest is None
        self.dest = dest.copy() if dest else DestinationConfig(platform_id="twitch")
        self.saved_service: Platform | None = None
        self._last_auto_name = ""
        self._last_auto_server = ""
        self.setWindowTitle("Add destination" if self.is_new else f"Edit \u201c{self.dest.name}\u201d")
        self.setMinimumWidth(640)
        self._build()
        self._load()

    # ---- UI ----------------------------------------------------------------
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(12)
        root.setSizeConstraint(QLayout.SetFixedSize)  # grow/shrink with the visible sections

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(10)

        self.platform = QComboBox()
        for p in self.registry.all():
            self.platform.addItem(badge_icon(p.color, p.initial), p.name, p.id)
        self.platform.currentIndexChanged.connect(self._platform_changed)
        form.addRow("Service", self.platform)

        self.name = QLineEdit()
        self.name.setPlaceholderText("e.g. Twitch \u2013 main channel")
        form.addRow("Name", self.name)

        srv_row = QHBoxLayout()
        self.server = QLineEdit()
        self.server.textChanged.connect(self._update_key_state)
        srv_row.addWidget(self.server, 1)
        self.server_presets = QToolButton()
        self.server_presets.setText("Servers \u25be")
        self.server_presets.setObjectName("Icon")
        self.server_presets.setPopupMode(QToolButton.InstantPopup)
        srv_row.addWidget(self.server_presets)
        form.addRow("Server URL", srv_row)

        key_row = QHBoxLayout()
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setPlaceholderText("Paste your stream key")
        key_row.addWidget(self.key, 1)
        self.show_key = QToolButton()
        self.show_key.setText("Show")
        self.show_key.setCheckable(True)
        self.show_key.toggled.connect(
            lambda on: (self.key.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password),
                        self.show_key.setText("Hide" if on else "Show")))
        key_row.addWidget(self.show_key)
        paste = QToolButton()
        paste.setText("Paste")
        paste.clicked.connect(self._paste_key)
        key_row.addWidget(paste)
        self.key_label = QLabel("Stream key")
        form.addRow(self.key_label, key_row)
        root.addLayout(form)

        self.help = QLabel()
        self.help.setObjectName("Help")
        self.help.setWordWrap(True)
        self.help.setOpenExternalLinks(True)
        self.help.setTextFormat(Qt.RichText)
        root.addWidget(self.help)
        self.note = QLabel()
        self.note.setObjectName("Note")
        self.note.setWordWrap(True)
        root.addWidget(self.note)

        # Save custom service
        self.save_service_box = QWidget()
        sl = QHBoxLayout(self.save_service_box)
        sl.setContentsMargins(0, 0, 0, 0)
        self.save_service = QCheckBox("Save this server as a reusable service named")
        self.service_name = QLineEdit()
        self.service_name.setPlaceholderText("e.g. Rumble")
        self.service_name.setEnabled(False)
        self.save_service.toggled.connect(self.service_name.setEnabled)
        sl.addWidget(self.save_service)
        sl.addWidget(self.service_name, 1)
        root.addWidget(self.save_service_box)

        # Output
        out = QGroupBox("Video sent to this destination")
        ol = QVBoxLayout(out)
        self.mode_copy = QRadioButton("Same as OBS (pass-through) \u2014 recommended, uses almost no CPU")
        self.mode_encode = QRadioButton("Re-encode for this destination (e.g. vertical for TikTok/Instagram, "
                                        "or a lower bitrate)")
        grp = QButtonGroup(self)
        grp.addButton(self.mode_copy)
        grp.addButton(self.mode_encode)
        ol.addWidget(self.mode_copy)
        ol.addWidget(self.mode_encode)

        self.encode_box = QWidget()
        ef = QFormLayout(self.encode_box)
        ef.setContentsMargins(26, 6, 0, 0)
        ef.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        res_row = QHBoxLayout()
        self.resolution = QComboBox()
        for val, label in RESOLUTIONS:
            self.resolution.addItem(label, val)
        self.resolution.currentIndexChanged.connect(self._res_changed)
        res_row.addWidget(self.resolution, 1)
        self.custom_w = QSpinBox()
        self.custom_w.setRange(160, 7680)
        self.custom_w.setSingleStep(2)
        self.custom_h = QSpinBox()
        self.custom_h.setRange(160, 7680)
        self.custom_h.setSingleStep(2)
        for sb in (self.custom_w, self.custom_h):
            sb.setButtonSymbols(QSpinBox.NoButtons)
            sb.setFixedWidth(80)
        self.custom_x = QLabel("\u00d7")
        for w in (self.custom_w, self.custom_x, self.custom_h):
            res_row.addWidget(w)
        ef.addRow("Resolution", res_row)
        self.fit = QComboBox()
        for k, v in FIT_MODES.items():
            self.fit.addItem(v, k)
        ef.addRow("If the shape differs", self.fit)
        self.fps = QComboBox()
        for v, label in FPS_CHOICES:
            self.fps.addItem(label, v)
        ef.addRow("Frame rate", self.fps)
        self.vbitrate = QSpinBox()
        self.vbitrate.setRange(300, 50000)
        self.vbitrate.setSingleStep(500)
        self.vbitrate.setSuffix(" kbps")
        self.vbitrate.setButtonSymbols(QSpinBox.NoButtons)
        ef.addRow("Video bitrate", self.vbitrate)
        self.encoder = QComboBox()
        for k, v in ENCODERS.items():
            self.encoder.addItem(v, k)
        ef.addRow("Encoder", self.encoder)
        self.abitrate = QComboBox()
        for v in AUDIO_CHOICES:
            self.abitrate.addItem(f"{v} kbps", v)
        ef.addRow("Audio bitrate", self.abitrate)
        ol.addWidget(self.encode_box)
        self.mode_encode.toggled.connect(self._mode_changed)
        root.addWidget(out)

        self.enabled = QCheckBox("Go live on this destination whenever OBS is streaming")
        root.addWidget(self.enabled)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setObjectName("Primary")
        buttons.button(QDialogButtonBox.Save).setText("Add destination" if self.is_new else "Save")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    # ---- data ----------------------------------------------------------------
    def _load(self) -> None:
        d = self.dest
        idx = self.platform.findData(d.platform_id)
        if idx < 0:
            idx = self.platform.findData(CUSTOM_ID)
        self.platform.blockSignals(True)
        self.platform.setCurrentIndex(idx)
        self.platform.blockSignals(False)
        self._apply_platform(self.registry.get(self.platform.currentData()), initial=True)
        self.name.setText(d.name)
        self.server.setText(d.server)
        self.key.setText(d.key)
        if self.is_new:
            self._platform_changed()
        self.mode_copy.setChecked(d.mode != "encode")
        self.mode_encode.setChecked(d.mode == "encode")
        self.encode_box.setVisible(d.mode == "encode")
        e = d.encode
        ridx = self.resolution.findData(e.resolution)
        if ridx < 0:
            size = e.size()
            ridx = self.resolution.findData("custom")
            if size:
                self.custom_w.setValue(size[0])
                self.custom_h.setValue(size[1])
        else:
            self.custom_w.setValue(1920)
            self.custom_h.setValue(1080)
        self.resolution.setCurrentIndex(ridx)
        self._res_changed()
        self.fit.setCurrentIndex(max(0, self.fit.findData(e.fit)))
        fidx = self.fps.findData(e.fps)
        if fidx < 0:
            self.fps.addItem(f"{e.fps} fps", e.fps)
            fidx = self.fps.count() - 1
        self.fps.setCurrentIndex(fidx)
        self.vbitrate.setValue(e.video_kbps)
        self.encoder.setCurrentIndex(max(0, self.encoder.findData(e.encoder)))
        aidx = self.abitrate.findData(e.audio_kbps)
        self.abitrate.setCurrentIndex(aidx if aidx >= 0 else self.abitrate.findData(160))
        self.enabled.setChecked(d.enabled)
        self._update_key_state()

    def _default_name(self, p: Platform) -> str:
        base = p.name if p.id != CUSTOM_ID else "Custom"
        if base not in self.existing_names:
            return base
        n = 2
        while f"{base} {n}" in self.existing_names:
            n += 1
        return f"{base} {n}"

    def _platform_changed(self) -> None:
        p = self.registry.get(self.platform.currentData())
        # Replace auto-filled values only; keep anything the user typed.
        if not self.name.text().strip() or self.name.text() == self._last_auto_name:
            self._last_auto_name = self._default_name(p)
            self.name.setText(self._last_auto_name)
        cur = self.server.text().strip()
        known_defaults = {s.url for q in self.registry.all() for s in q.servers}
        if not cur or cur == self._last_auto_server or cur in known_defaults:
            self._last_auto_server = p.default_server
            self.server.setText(p.default_server)
        self._apply_platform(p)

    def _apply_platform(self, p: Platform, initial: bool = False) -> None:
        self.server.setPlaceholderText(p.server_placeholder)
        self.key_label.setText(p.key_label)
        menu = QMenu(self)
        for s in p.servers:
            act = QAction(f"{s.label}   \u2014   {s.url}", menu)
            act.triggered.connect(lambda _=False, u=s.url: self.server.setText(u))
            menu.addAction(act)
        self.server_presets.setMenu(menu)
        self.server_presets.setVisible(len(p.servers) > 0)
        html = p.help_text.replace("&", "&amp;").replace("<", "&lt;")
        if p.help_url:
            html += f'<br><a href="{p.help_url}">Open {p.name} \u2197</a>'
        self.help.setText(html)
        self.help.setVisible(bool(html))
        self.note.setText(p.notes)
        self.note.setVisible(bool(p.notes))
        self.save_service_box.setVisible(p.id == CUSTOM_ID and self.is_new)
        if p.id != CUSTOM_ID:
            self.save_service.setChecked(False)

    def _mode_changed(self, encode: bool) -> None:
        self.encode_box.setVisible(encode)


    def _update_key_state(self) -> None:
        srv = self.server.text().strip()
        rtmp = is_rtmp(srv) or not srv
        self.key.setEnabled(rtmp)
        if not rtmp:
            self.key.setPlaceholderText("Not used for this protocol \u2014 put everything in the server URL")
        else:
            self.key.setPlaceholderText("Paste your stream key")

    def _res_changed(self) -> None:
        custom = self.resolution.currentData() == "custom"
        for w in (self.custom_w, self.custom_x, self.custom_h):
            w.setVisible(custom)
        self.fit.setEnabled(self.resolution.currentData() != "source")

    def _paste_key(self) -> None:
        text = (QGuiApplication.clipboard().text() or "").strip()
        if text:
            self.key.setText(text)

    def _accept(self) -> None:
        p = self.registry.get(self.platform.currentData())
        name = self.name.text().strip() or self._default_name(p)
        server = self.server.text().strip()
        key = self.key.text().strip() if self.key.isEnabled() else ""
        err = validate_server(server)
        if err:
            QMessageBox.warning(self, "Check the server URL", err)
            self.server.setFocus()
            return
        if is_rtmp(server) and not key and p.id != CUSTOM_ID:
            QMessageBox.warning(self, "Stream key needed",
                                f"Paste your {p.name} stream key. {p.help_text}")
            self.key.setFocus()
            return
        if key and any(c.isspace() for c in key):
            QMessageBox.warning(self, "Check the stream key", "The stream key can't contain spaces.")
            self.key.setFocus()
            return
        if key and is_rtmp(key):
            QMessageBox.warning(self, "Check the stream key",
                                "That looks like a server URL, not a stream key. Put the URL in "
                                "\u201cServer URL\u201d and only the key here.")
            self.key.setFocus()
            return
        if name in self.existing_names:
            QMessageBox.warning(self, "Name already used", f"You already have a destination called \u201c{name}\u201d.")
            self.name.setFocus()
            return
        if self.save_service.isChecked() and self.save_service_box.isVisible():
            sname = self.service_name.text().strip()
            if not sname:
                QMessageBox.warning(self, "Service name", "Type a name for the new service.")
                self.service_name.setFocus()
                return
            if any(q.name.lower() == sname.lower() for q in self.registry.all()):
                QMessageBox.warning(self, "Service name", f"A service called \u201c{sname}\u201d already exists.")
                self.service_name.setFocus()
                return
            self.saved_service = self.registry.add_custom(sname, server)
            p = self.saved_service
            if name == self._last_auto_name:
                name = sname

        d = self.dest
        d.name = name
        d.platform_id = p.id
        d.server = server
        d.key = key
        d.enabled = self.enabled.isChecked()
        d.mode = "encode" if self.mode_encode.isChecked() else "copy"
        res = self.resolution.currentData()
        if res == "custom":
            w = self.custom_w.value() // 2 * 2
            h = self.custom_h.value() // 2 * 2
            res = f"{w}x{h}"
        d.encode = EncodeSettings(
            resolution=res,
            fit=self.fit.currentData(),
            fps=int(self.fps.currentData()),
            video_kbps=self.vbitrate.value(),
            audio_kbps=int(self.abitrate.currentData()),
            encoder=self.encoder.currentData(),
            x264_preset=d.encode.x264_preset,
        )
        self.accept()

    def result_destination(self) -> DestinationConfig:
        return self.dest


def open_url(url: str) -> None:
    QDesktopServices.openUrl(QUrl(url))
