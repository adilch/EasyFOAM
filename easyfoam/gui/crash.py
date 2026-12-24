"""Unexpected errors: caught, written to the log and shown in a dialog that says what to do, instead of vanishing.

``Watch`` stands behind the whole program. Python errors that nothing caught, in any thread, end up in it, and so do
the warnings of Qt. The program carries on after an error: Qt goes back to waiting for the next click.
"""

from __future__ import annotations

import sys
import threading
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QtMsgType, QUrl, Signal, qInstallMessageHandler
from PySide6.QtGui import QDesktopServices, QFont, QGuiApplication
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from easyfoam import problems
from easyfoam.gui.icons import icon
from easyfoam.gui.style import set_primary
from easyfoam.problems import Problem, log

ANY_THREAD = Qt.ConnectionType.QueuedConnection  # errors in other threads are shown from the main one


class ProblemDialog(QDialog):
    """What happened, what it means for the project, and the report to send."""

    def __init__(self, heading: str, text: str, problem: Problem | None, about: str = "", parent: QWidget | None = None,
                 closing: str = "Carry on") -> None:  # fmt: skip
        super().__init__(parent)
        self.setWindowTitle("EasyFOAM")
        self.resize(760, 520)
        self.problem = problem
        head = QLabel(heading)
        head.setProperty("role", "heading")
        head.setWordWrap(True)
        body = QLabel(text)
        body.setWordWrap(True)
        self.report = QPlainTextEdit(problems.report(problem, about))
        self.report.setFont(QFont("Consolas", 9))
        self.report.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.hint = QLabel(
            "This report is what you can send. Names of people, computers and folders are taken out, but read it "
            "through first: an issue on GitHub is public. Nothing is sent unless you send it."
        )
        self.hint.setWordWrap(True)

        self.github = QPushButton(icon("external-link"), " Report on GitHub…")
        self.github.setToolTip("Copy the report and open the page where you can paste it (you need a GitHub account).")
        self.github.clicked.connect(lambda _checked=False: self.open_github())
        self.copy = QPushButton(icon("file-text"), " Copy the report")
        self.copy.clicked.connect(lambda _checked=False: self.copy_report())
        self.show_log = QPushButton(icon("folder-open"), " Open the log")
        self.show_log.setToolTip("The log of this and earlier sessions, to attach to the report if someone asks for it.")
        self.show_log.setEnabled(problems.log_path() is not None)
        self.show_log.clicked.connect(lambda _checked=False: open_log())
        self.carry_on = QPushButton(closing)
        self.carry_on.clicked.connect(self.accept)
        set_primary(self.carry_on)
        self.carry_on.setDefault(True)

        row = QHBoxLayout()
        for button in (self.github, self.copy, self.show_log):
            row.addWidget(button)
        row.addStretch(1)
        row.addWidget(self.carry_on)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addWidget(head)
        layout.addWidget(body)
        layout.addWidget(self.report, 1)
        layout.addWidget(self.hint)
        layout.addLayout(row)
        self.carry_on.setFocus()

    def copy_report(self) -> None:
        QGuiApplication.clipboard().setText(self.report.toPlainText())
        self.hint.setText("The report is copied.")

    def open_github(self) -> None:
        self.copy_report()
        link = problems.issue_link(self.problem.title if self.problem else "")
        if QDesktopServices.openUrl(QUrl(link)):
            self.hint.setText("The report is copied and the page is open in your browser. Paste the report there (Ctrl+V), "
                              "say what you did just before, and press Create.")  # fmt: skip
        else:
            self.hint.setText(f"The report is copied. The browser could not be opened; the page is {problems.NEW_ISSUE}")


def open_log() -> bool:
    path = problems.log_path()
    return path is not None and QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


class Watch(QObject):
    """Catches what nothing else caught."""

    _caught = Signal(object)

    def __init__(self, folder: Path) -> None:
        super().__init__()
        self.folder = Path(folder)
        self.sentinel = problems.Sentinel(self.folder)
        self.dialog: ProblemDialog | None = None
        self.window = None  # the main window, once there is one
        self._times: Counter[str] = Counter()  # how often each error came
        self._before: tuple[Callable, Callable] | None = None
        self._qt_before = None
        self._caught.connect(self.show, ANY_THREAD)

    # ------------------------------------------------------------- catching

    def install(self) -> Problem | None:
        """Start watching. Returns the crash that ended an earlier session, if one did."""
        problems.start(self.folder)
        log.info("--- %s", problems.versions())
        crashed = self.sentinel.left_behind()
        if crashed is not None:
            log.error("The last session ended in a crash:\n%s", crashed.trace)
        self.sentinel.stand_by()
        self._before = (sys.excepthook, threading.excepthook)
        sys.excepthook = self._python_error
        threading.excepthook = lambda args: self._python_error(args.exc_type, args.exc_value, args.exc_traceback)
        self._qt_before = qInstallMessageHandler(self._qt_message)
        return crashed

    def remove(self) -> None:
        """Stop watching; the session ended as it should."""
        if self._before is None:
            return
        sys.excepthook, threading.excepthook = self._before
        self._before = None
        qInstallMessageHandler(self._qt_before)
        log.info("--- closed")
        self.sentinel.stand_down()
        problems.stop()

    def _python_error(self, kind, error, trace) -> None:
        if self._before is not None and sys.stderr is not None:
            self._before[0](kind, error, trace)  # on the console as well, for whoever started EasyFOAM from one
        if error is None or issubclass(kind, (KeyboardInterrupt, SystemExit)):
            return
        try:
            self.record(error.with_traceback(trace))
        except Exception:  # reporting an error must never cause the next one
            log.warning("An error of the kind %s could not be described", kind.__name__)

    def record(self, error: BaseException) -> None:
        """Log an error and, the first time it comes, show it. Drawing code may fail many times a second: its error
        is written once in full and then only counted."""
        problem = Problem.from_error(error)
        self._times[problem.where] += 1
        times = self._times[problem.where]
        if times == 1:
            log.error("%s\n%s", problem.title, problem.trace)
            self._caught.emit(problem)
        elif times in (10, 100) or times % 1000 == 0:
            log.error("%s (%d times so far)", problem.title, times)

    def _qt_message(self, kind, context, text) -> None:
        if kind in (QtMsgType.QtWarningMsg, QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg):
            self._times[text] += 1
            if self._times[text] == 1:
                log.warning("Qt: %s", text)
        if sys.stderr is not None:
            print(text, file=sys.stderr)

    # -------------------------------------------------------------- showing

    def _saved(self) -> str:
        """Save the project now, and say how that went."""
        window = self.window
        if window is None or window.project is None:
            return ""
        try:
            saved = window.save_project() or not window._unsaved()
        except Exception as exc:  # whatever is broken may be the project itself
            log.exception("Could not save after the error")
            return f"Your project could not be saved: {exc}. What it held before the last changes is on the disk."
        if saved:
            return "Your project is saved."
        return "Your last changes are not saved: see the message above the steps."

    def show(self, problem: Problem) -> None:
        if self.dialog is not None:
            return  # one at a time; the others are in the log, which goes along with the report
        running = self.window is not None and self.window.thread is not None
        text = " ".join(part for part in (
            "EasyFOAM met an error it was not prepared for.", self._saved(),
            "The running task is not affected." if running else "",
            "You can carry on. If something looks wrong afterwards, close EasyFOAM and open the project again.",
        ) if part)  # fmt: skip
        self.open_dialog("Something went wrong", text, problem)

    def show_crash(self, problem: Problem) -> None:
        """At the start: the last session did not end by itself."""
        self.open_dialog(
            "EasyFOAM closed unexpectedly the last time",
            "It ended in a crash, not by you closing it. Projects are saved as you work, so at most the last second is "
            "missing. If it happens again, a newer driver for the graphics card can help.", problem)  # fmt: skip

    def show_report(self) -> None:
        """Asked for by the user: something is wrong, but no error was raised."""
        self.open_dialog("Report a problem",
                         "Something not right, or an idea to make EasyFOAM better? Say it in the first line of the report. "
                         "The rest tells which version you have and what EasyFOAM did last.", None, "Close")  # fmt: skip

    def open_dialog(self, heading: str, text: str, problem: Problem | None, closing: str = "Carry on") -> None:
        about = self.window.about_project() if self.window is not None else ""
        self.dialog = ProblemDialog(heading, text, problem, about, self.window, closing)
        self.dialog.finished.connect(self._closed)
        self.dialog.open()  # does not hold anything up: the running task keeps being followed

    def _closed(self, _result: int) -> None:
        dialog, self.dialog = self.dialog, None
        if dialog is not None:
            dialog.deleteLater()

