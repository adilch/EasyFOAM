"""The dialog that says in plain words why a task failed and changes the settings that help."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from easyfoam.failures import Explanation, Fix
from easyfoam.gui.icons import icon
from easyfoam.gui.layout import FoldingGroup
from easyfoam.gui.style import set_primary

AGAIN = {"run": "run again", "mesh": "make the mesh again"}


def _text(text: str, role: str = "") -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setTextFormat(Qt.TextFormat.PlainText)  # names of shapes and files are shown as they are
    if role:
        label.setProperty("role", role)
    return label


class Choice(QWidget):
    """A tick box whose text wraps; a click on the text counts too."""

    toggled = Signal(bool)

    def __init__(self, fix: Fix, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.fix = fix
        self.box = QCheckBox()
        self.box.setChecked(fix.likely)
        self.box.setAccessibleName(fix.text)
        self.box.toggled.connect(self.toggled)
        self.label = _text(fix.text)
        self.label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        row = QHBoxLayout(self)
        row.setContentsMargins(4, 1, 0, 1)
        row.setSpacing(8)
        row.addWidget(self.box, 0, Qt.AlignmentFlag.AlignTop)
        row.addWidget(self.label, 1)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mouseReleaseEvent(self, event) -> None:
        if self.rect().contains(event.position().toPoint()):
            self.box.toggle()


class FailureDialog(QDialog):
    """What happened, what usually helps (ticked where it is likely), what to look at, and OpenFOAM's own words."""

    chosen = Signal(list, str)  # the fixes to apply, and what to start after them ("run", "mesh" or "")
    go = Signal(str)  # where the user wants to look: a step, "log", "openfoam", "report" or "folder"

    def __init__(self, found: Explanation, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.found = found
        self.setWindowTitle("EasyFOAM")
        self.setMinimumWidth(640)
        layout = QVBoxLayout(self)
        layout.setSpacing(9)
        layout.addWidget(_text(found.title, "heading"))
        layout.addWidget(_text(found.text))

        self.choices = [Choice(fix) for fix in found.fixes]
        self.links: list[QPushButton] = []
        likely = any(fix.likely for fix in found.fixes)
        if likely:
            self._add_choices(layout, "What helps")
            self._add_hints(layout, "Also worth a look")
        else:  # the reason is one of the things to look at
            self._add_hints(layout, "Look at this first" if self.choices else "What to do")
            self._add_choices(layout, "If that is as it should be")

        self.said = QPlainTextEdit(found.said, readOnly=True)
        self.said.setFont(QFont("Consolas", 9))
        self.said.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.said.setFixedHeight(130)
        if found.said:
            words = FoldingGroup("What OpenFOAM said", "failure.said", folded=True)
            inside = QVBoxLayout()
            inside.addWidget(self.said)
            words.setLayout(inside)
            words.folded_changed.connect(lambda _folded: self.adjustSize())
            layout.addWidget(words)

        self.log = QPushButton(icon("terminal"), " Show the log")
        self.log.clicked.connect(lambda _checked=False: self._leave("log"))
        self.only = QPushButton()
        self.only.clicked.connect(lambda _checked=False: self._choose(""))
        self.close_button = QPushButton("Close")
        self.close_button.clicked.connect(self.reject)
        self.do = QPushButton()
        self.do.clicked.connect(lambda _checked=False: self._choose(found.again))
        self.offers = bool(found.again) and (bool(self.choices) or found.again == "mesh")
        row = QHBoxLayout()
        row.addWidget(self.log)
        row.addStretch(1)
        row.addWidget(self.close_button)
        if self.choices:
            row.addWidget(self.only)
        if self.offers:
            row.addWidget(self.do)
            set_primary(self.do)
        layout.addStretch(1)
        layout.addSpacing(4)
        layout.addLayout(row)
        self._update()

    def _add_choices(self, layout: QVBoxLayout, heading: str) -> None:
        if not self.choices:
            return
        layout.addSpacing(4)
        layout.addWidget(_text(heading, "subheading"))
        for choice in self.choices:
            choice.toggled.connect(lambda _on: self._update())
            layout.addWidget(choice)

    def _add_hints(self, layout: QVBoxLayout, heading: str) -> None:
        if not self.found.hints:
            return
        layout.addSpacing(4)
        layout.addWidget(_text(heading, "subheading"))
        for hint in self.found.hints:
            row = QHBoxLayout()
            row.setContentsMargins(4, 0, 0, 0)
            row.addWidget(_text(hint.text), 1)
            if hint.go:
                link = QPushButton(hint.label or f"Go to {hint.go}")
                link.clicked.connect(lambda _checked=False, where=hint.go: self._leave(where))
                row.addWidget(link, 0, Qt.AlignmentFlag.AlignTop)
                self.links.append(link)
            layout.addLayout(row)

    def ticked(self) -> list[Fix]:
        return [choice.fix for choice in self.choices if choice.box.isChecked()]

    def _update(self) -> None:
        """The buttons say what they will do with what is ticked."""
        count = len(self.ticked())
        again = AGAIN.get(self.found.again, "")
        if self.choices:
            self.do.setText(f"Change {'these' if count > 1 else 'it'} and {again}")
            self.do.setEnabled(count > 0)
            self.only.setEnabled(count > 0)
            self.only.setText("Only change these" if count > 1 else "Only change it")
        else:
            self.do.setText(again.capitalize())
        main = self.do if self.offers and self.do.isEnabled() else self.close_button
        main.setDefault(True)

    def _choose(self, again: str) -> None:
        fixes = self.ticked()
        self.accept()
        self.chosen.emit(fixes, again)

    def _leave(self, where: str) -> None:
        self.reject()
        self.go.emit(where)
