"""The dialog of the set-up check: what EasyFOAM needs, what is there, and what to type for what is not."""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication, Qt, QThread, Signal
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from easyfoam.gui import state, style
from easyfoam.gui.icons import icon
from easyfoam.gui.style import set_primary
from easyfoam.setupcheck import Item, check_setup, ready, summary

INTRO = ("EasyFOAM is the window; OpenFOAM makes the meshes and does the calculations. On Windows, OpenFOAM lives "
         "inside Linux, which Windows can run itself (WSL). This is how it stands on this computer:")  # fmt: skip
MARKS = {"ok": "circle-check", "missing": "circle-x", "optional": "circle-dashed"}
WORDS = {"ok": "there", "missing": "missing", "optional": "not there, not needed"}


def _text(text: str, role: str = "") -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)  # an address can be copied out of it
    if role:
        label.setProperty("role", role)
    return label


_looking: set[CheckThread] = set()  # checks under way: kept until they end, whatever becomes of their dialog
_waits_at_quit = False


def _wait_for_checks() -> None:
    for thread in list(_looking):
        thread.wait(30000)


class CheckThread(QThread):
    """The check asks Windows and Linux, which takes a few seconds: not in the window's own thread.

    It belongs to no dialog: one that is closed, or gone, while the check is under way leaves it to end by itself,
    and the program waits for it before it quits.
    """

    done = Signal(list)

    def __init__(self) -> None:
        super().__init__()
        global _waits_at_quit
        _looking.add(self)
        self.finished.connect(self._ended)  # in the thread of the window, where this object lives
        app = QCoreApplication.instance()
        if app is not None and not _waits_at_quit:
            app.aboutToQuit.connect(_wait_for_checks)
            _waits_at_quit = True

    def run(self) -> None:
        self.done.emit(check_setup())

    def _ended(self) -> None:
        _looking.discard(self)


class Row(QFrame):
    """One thing that is needed: a mark, its name, what was found, and what to type if it is missing."""

    def __init__(self, item: Item, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.item = item
        colour = {"ok": style.OK, "missing": style.ERROR, "optional": style.MUTED}[item.state]
        self.mark = QLabel()
        self.mark.setPixmap(icon(MARKS[item.state], colour).pixmap(20, 20))
        self.mark.setAccessibleName(WORDS[item.state])
        self.name = _text(item.name, "subheading")
        self.found = _text(item.found)
        texts = QVBoxLayout()
        texts.setSpacing(3)
        texts.addWidget(self.name)
        texts.addWidget(self.found)
        self.to_do = _text(item.to_do) if item.to_do else None
        if self.to_do is not None:
            texts.addWidget(self.to_do)
        self.commands: QPlainTextEdit | None = None
        self.copy: QPushButton | None = None
        if item.commands:
            if item.where:
                where = _text(f"Type in {item.where}:")
                where.setStyleSheet(f"color: {style.MUTED};")
                texts.addWidget(where)
            self.commands = QPlainTextEdit("\n".join(item.commands), readOnly=True)
            self.commands.setFont(QFont("Consolas", 9))
            self.commands.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
            self.commands.setFixedHeight(self.commands.fontMetrics().lineSpacing() * len(item.commands) + 18)
            self.commands.setAccessibleName(f"Commands for {item.name}")
            self.copy = QPushButton(icon("file-text"), " Copy")
            self.copy.setToolTip("Copy the commands, to paste them where they are typed (right-click there, or Ctrl+V)")
            self.copy.clicked.connect(self._copy)
            line = QHBoxLayout()
            line.addWidget(self.commands, 1)
            line.addWidget(self.copy, 0, Qt.AlignmentFlag.AlignTop)
            texts.addLayout(line)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 4, 0, 4)
        row.setSpacing(10)
        row.addWidget(self.mark, 0, Qt.AlignmentFlag.AlignTop)
        row.addLayout(texts, 1)

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText("\n".join(self.item.commands))
        self.copy.setText(" Copied")


class SetupDialog(QDialog):
    """OpenFOAM > Check the set-up, and by itself at the start for as long as OpenFOAM is missing."""

    checked = Signal(list)  # the items of a check that has just ended

    def __init__(self, parent: QWidget | None = None, items: list[Item] | None = None, at_start: bool = False) -> None:
        super().__init__(parent)
        self.setWindowTitle("Set-up check")
        self.setMinimumSize(660, 420)
        self.items: list[Item] = []
        self.rows: list[Row] = []
        self._thread: CheckThread | None = None

        layout = QVBoxLayout(self)
        layout.setSpacing(9)
        layout.addWidget(_text("Is everything there?", "heading"))
        layout.addWidget(_text(INTRO))
        self._inside = QWidget()
        self._list = QVBoxLayout(self._inside)
        self._list.setContentsMargins(0, 0, 6, 0)
        self._list.setSpacing(6)
        self._list.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(self._inside)
        layout.addWidget(scroll, 1)
        self.result = _text("", "heading")
        layout.addWidget(self.result)

        self.at_start = QCheckBox("Show this at the start while OpenFOAM is missing")
        self.at_start.setChecked(state.load_setup_check_at_start())
        self.at_start.toggled.connect(state.save_setup_check_at_start)
        self.again = QPushButton(icon("refresh-cw"), " Check again")
        self.again.clicked.connect(self.check)
        self.close_button = QPushButton("Close")
        self.close_button.clicked.connect(self.accept)
        set_primary(self.close_button)
        buttons = QHBoxLayout()
        buttons.addWidget(self.at_start)
        buttons.addStretch(1)
        buttons.addWidget(self.again)
        buttons.addWidget(self.close_button)
        layout.addLayout(buttons)
        self.at_start.setVisible(at_start or not state.load_setup_check_at_start())
        if items is None:
            self.check()
        else:
            self.show_items(items)

    def check(self) -> None:
        """Look again; the window stays usable meanwhile."""
        if self._thread is not None:
            return
        self.again.setEnabled(False)
        self.result.setStyleSheet("")
        self.result.setText("Looking at this computer…")
        self._thread = CheckThread()
        self._thread.done.connect(self._checked)
        self._thread.start()

    def _checked(self, items: list) -> None:
        self._thread = None
        self.again.setEnabled(True)
        self.show_items(items)
        self.checked.emit(items)

    def show_items(self, items: list[Item]) -> None:
        for row in self.rows:
            self._list.removeWidget(row)
            row.deleteLater()
        self.items = list(items)
        self.rows = [Row(item) for item in self.items]
        for index, row in enumerate(self.rows):
            self._list.insertWidget(index, row)
        self.result.setText(summary(self.items))
        self.result.setStyleSheet(f"color: {style.OK if ready(self.items) else style.ERROR};")
        self._inside.adjustSize()
        wanted = self._inside.sizeHint().height() + 210  # the heading, the result and the buttons around the list
        self.resize(max(self.width(), 720), min(max(wanted, self.minimumHeight()), 780))

    def done(self, result: int) -> None:
        thread, self._thread = self._thread, None
        if thread is not None:  # closed while it was looking: the check ends by itself, and shows nothing here
            thread.done.disconnect(self._checked)
        super().done(result)
