"""Settings dialog."""

from __future__ import annotations

import secrets

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QGroupBox, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
                               QSpinBox, QVBoxLayout)

from ..config import AppSettings
from .theme import badge_icon


class SettingsDialog(QDialog):
    def __init__(self, parent, settings: AppSettings, used_platform_ids: set[str]) -> None:
        super().__init__(parent)
        self.settings = settings
        self.used_platform_ids = used_platform_ids
        self.removed_services: list[str] = []
        self.setWindowTitle("Settings")
        self.setMinimumWidth(560)
        root = QVBoxLayout(self)
        root.setSpacing(12)

        obs = QGroupBox("Connection from OBS")
        f = QFormLayout(obs)
        f.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.port = QSpinBox()
        self.port.setRange(1024, 65535)
        self.port.setValue(settings.port)
        f.addRow("Port", self.port)
        key_row = QHBoxLayout()
        self.key = QLineEdit(settings.ingest_key)
        self.key.setMaxLength(64)
        key_row.addWidget(self.key, 1)
        regen = QPushButton("New key")
        regen.clicked.connect(lambda: self.key.setText("live_" + secrets.token_hex(6)))
        key_row.addWidget(regen)
        f.addRow("OBS stream key", key_row)
        self.lan = QCheckBox("Allow OBS on another computer on my network to connect")
        self.lan.setChecked(settings.allow_lan)
        f.addRow("", self.lan)
        lan_note = QLabel("Leave this off if OBS runs on this PC. When on, Windows may ask to allow "
                          "MultiStream through the firewall, and OBS on the other PC uses this PC's IP "
                          "address instead of 127.0.0.1.")
        lan_note.setWordWrap(True)
        lan_note.setProperty("muted", True)
        f.addRow("", lan_note)
        root.addWidget(obs)

        svc = QGroupBox("Your saved services")
        sl = QVBoxLayout(svc)
        self.services = QListWidget()
        self.services.setMinimumHeight(90)
        for p in settings.registry.custom:
            it = QListWidgetItem(badge_icon(p.color, p.initial), f"{p.name}    {p.default_server}")
            it.setData(Qt.UserRole, p.id)
            self.services.addItem(it)
        sl.addWidget(self.services)
        row = QHBoxLayout()
        hint = QLabel("Add a service: Add destination \u2192 Service: Custom server \u2192 \u201cSave as a reusable service\u201d.")
        hint.setWordWrap(True)
        hint.setProperty("muted", True)
        row.addWidget(hint, 1)
        rm = QPushButton("Remove")
        rm.clicked.connect(self._remove_service)
        row.addWidget(rm)
        sl.addLayout(row)
        root.addWidget(svc)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setObjectName("Primary")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _remove_service(self) -> None:
        it = self.services.currentItem()
        if not it:
            return
        pid = it.data(Qt.UserRole)
        if pid in self.used_platform_ids:
            QMessageBox.information(self, "Service in use",
                                    "A destination still uses this service. Change or remove that destination first.")
            return
        self.removed_services.append(pid)
        self.services.takeItem(self.services.row(it))

    def _accept(self) -> None:
        key = self.key.text().strip()
        if not key or not all(c.isalnum() or c in "-_" for c in key):
            QMessageBox.warning(self, "OBS stream key", "Use only letters, numbers, - and _ in the key.")
            return
        self.result_port = self.port.value()
        self.result_key = key
        self.result_lan = self.lan.isChecked()
        self.accept()
