"""What the window shows when a project cannot simply be opened or saved: the banner over the steps and the list of
earlier versions."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from easyfoam.gui.style import set_primary
from easyfoam.model import Project
from easyfoam.solvers import SOLVERS
from easyfoam.storage import Version, versions


class Banner(QFrame):
    """A line across the window that stays until its reason is gone, with buttons for what can be done about it."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("banner")
        self.text = QLabel()
        self.text.setWordWrap(True)
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 7, 10, 7)
        row.addWidget(self.text, 1)
        self.buttons: list[QPushButton] = []
        self.hide()

    def tell(self, kind: str, text: str, buttons: dict) -> None:
        """Show a message (``kind``: warning or error) with buttons, each with what it does."""
        self.clear()
        self.setProperty("kind", kind)
        self.style().unpolish(self)
        self.style().polish(self)
        self.text.setText(text)
        for label, action in buttons.items():
            button = QPushButton(label)
            button.clicked.connect(lambda _checked=False, act=action: act())
            self.layout().addWidget(button)
            self.buttons.append(button)
        self.show()

    def clear(self) -> None:
        self.hide()
        self.text.setText("")
        for button in self.buttons:
            button.hide()
            button.deleteLater()
        self.buttons = []


def when_in_words(when: dt.datetime, now: dt.datetime | None = None) -> str:
    now = now or dt.datetime.now()
    days = (now.date() - when.date()).days
    day = {0: "today", 1: "yesterday"}.get(days, f"{when.day} {when:%B}" + (f" {when.year}" if when.year != now.year else ""))
    return f"{day} at {when:%H:%M:%S}"


def about(version: Version) -> str:
    """What a version holds, in a few words, or "" if it cannot be read."""
    data = version.data()
    try:
        project = Project.from_dict(data or {})
    except ValueError:
        return ""
    if data is None:
        return ""
    solver = SOLVERS.get(project.physics.solver)
    shapes = len(project.shapes)
    parts = [solver.label.split(" (")[0] if solver else project.physics.solver,
             f"{shapes} shape{'' if shapes == 1 else 's'}" if shapes else "no shapes",
             f"end {project.run.end_time:g} " + ("iterations" if solver and solver.steady else "s")]  # fmt: skip
    return ", ".join(parts)


def usable_versions(case_dir: Path) -> list[Version]:
    """The earlier versions that can still be read, newest first."""
    return [v for v in versions(case_dir) if about(v)]


class VersionsDialog(QDialog):
    """Pick an earlier version of a project to go back to."""

    def __init__(self, found: list[Version], reason: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Earlier versions")
        self.resize(560, 420)
        intro = QLabel(reason or "EasyFOAM keeps the project as it was before each change: the last five versions, and "
                       "one about every ten minutes before those. The version you go back from is kept too.")  # fmt: skip
        intro.setWordWrap(True)
        self.list = QListWidget()
        for version in found:
            item = QListWidgetItem(f"Until {when_in_words(version.when)}\n{about(version)}")
            item.setData(Qt.ItemDataRole.UserRole, version)
            self.list.addItem(item)
        self.list.setCurrentRow(0)
        self.list.itemDoubleClicked.connect(lambda _item: self.accept())
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.go_back = buttons.addButton("Go back to this version", QDialogButtonBox.ButtonRole.AcceptRole)
        set_primary(self.go_back)
        self.go_back.setEnabled(bool(found))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addWidget(self.list, 1)
        layout.addWidget(buttons)

    def chosen(self) -> Version | None:
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else None
