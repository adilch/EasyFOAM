"""The dialog of the mesh sensitivity study: which other meshes to run, and how the key numbers change with them."""

from __future__ import annotations

from collections.abc import Sequence
from html import escape
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from easyfoam import meshstudy as ms
from easyfoam.gui.icons import icon
from easyfoam.gui.style import set_primary
from easyfoam.model import Project
from easyfoam.pace import in_words

VERDICT_COLOURS = {ms.OK: "#15803d", ms.LOOK: "#b45309", ms.FAIL: "#b91c1c"}


def _hint(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setStyleSheet("color: gray;")
    return label


class MeshStudyDialog(QDialog):
    """Choose the other meshes, run them, and read how far the key numbers depend on the mesh."""

    run_requested = Signal(str, float)  # the plan and the refinement ratio
    stop_requested = Signal()

    def __init__(self, project: Project, seconds: float | None = None, has_results: bool = True,
                 study: ms.Study | None = None, changed: Sequence = (), parent: QWidget | None = None) -> None:  # fmt: skip
        super().__init__(parent)
        self.setWindowTitle("Mesh sensitivity")
        self.setWindowIcon(icon("result-mesh-study"))
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self._project = project
        self._seconds = seconds  # how long the project's own run took, if it is known
        self._has_results = has_results
        self._running = False
        self._ready = False
        self.study: ms.Study | None = None

        self.kind = QComboBox()
        for key, (label, _steps) in ms.PLANS.items():
            self.kind.addItem(label, key)
        self.kind.setToolTip("The meshes that are run beside the project's own. Three meshes give an order and an "
                             "uncertainty; two give the change only.")  # fmt: skip
        self.ratio = QDoubleSpinBox()
        self.ratio.setRange(*ms.RATIOS)
        self.ratio.setSingleStep(0.1)
        self.ratio.setDecimals(2)
        self.ratio.setValue(ms.DEFAULT_RATIO)
        self.ratio.setToolTip("Cells in each direction from one mesh to the next finer. 1.5 is a good step; below 1.3 "
                              "the meshes are too alike to tell a trend from the noise.")  # fmt: skip
        self.preview = QLabel()
        self.preview.setWordWrap(True)
        self.preview.setTextFormat(Qt.TextFormat.PlainText)
        self.run_button = QPushButton(icon("play"), " Run the study")
        set_primary(self.run_button)
        self.stop_button = QPushButton(icon("square"), " Stop")
        self.stop_button.setVisible(False)
        self.progress = _hint("")
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.table = QTableWidget()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.currentCellChanged.connect(lambda row, _c, _r, _p: self._show_note(row))
        self.row_note = QLabel()
        self.row_note.setWordWrap(True)
        self.row_note.setTextFormat(Qt.TextFormat.RichText)
        self.notes = _hint("")
        self.csv_button = QPushButton(icon("save"), " Save the table…")
        self.csv_button.setToolTip("The table as a CSV file, for a spreadsheet. The report of the project (Ctrl+Shift+R) "
                                   "includes the study by itself.")  # fmt: skip
        self.csv_button.setEnabled(False)
        close = QPushButton("Close")
        close.clicked.connect(self.close)

        form = QFormLayout()
        form.addRow("Meshes", self.kind)
        form.addRow("Cells from mesh to mesh", self.ratio)
        form.addRow("", self.preview)
        row = QHBoxLayout()
        row.addWidget(self.run_button)
        row.addWidget(self.stop_button)
        row.addWidget(self.progress, 1)
        buttons = QHBoxLayout()
        buttons.addWidget(self.csv_button)
        buttons.addStretch(1)
        buttons.addWidget(close)
        layout = QVBoxLayout(self)
        layout.addWidget(_hint(
            "The same project is meshed and run on coarser or finer meshes, and the key numbers (discharge, levels, "
            "heads, depths) are set side by side. If they change little, the mesh is fine enough; if not, the "
            "numbers are those of the mesh rather than of the flow."
        ))
        layout.addLayout(form)
        layout.addLayout(row)
        layout.addWidget(self.summary)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.row_note)
        layout.addWidget(self.notes)
        layout.addLayout(buttons)
        self.resize(1180, 700)

        self.kind.currentIndexChanged.connect(lambda _i: self._show_plan())
        self.ratio.valueChanged.connect(lambda _v: self._show_plan())
        self.run_button.clicked.connect(lambda: self.run_requested.emit(self.kind.currentData(), self.ratio.value()))
        self.stop_button.clicked.connect(self.stop_requested)
        self.csv_button.clicked.connect(lambda: self.save_table())
        if study is not None:
            index = self.kind.findData(study.kind)
            self.kind.setCurrentIndex(max(index, 0))
            self.ratio.setValue(min(max(study.ratio, ms.RATIOS[0]), ms.RATIOS[1]))
        self._show_plan()
        self.show_study(study, changed)

    # --- what will be run ---------------------------------------------------------------------------------------

    def _show_plan(self) -> None:
        project, ratio = self._project, self.ratio.value()
        problem = ""
        lines = []
        try:
            levels = ms.plan(project, self.kind.currentData(), ratio)
            total = 0.0
            for level in levels:
                if level.step == 0:
                    cells = " × ".join(str(n) for n in project.mesh.base.cells)
                    lines.append(f"this mesh: {cells} cells in the base mesh (the project itself)")
                    continue
                cells = " × ".join(str(n) for n in ms.scaled(project, ratio**level.step)[0].mesh.base.cells)
                share = ms.work(project, level)
                total += share
                cost = in_words(share * self._seconds) if self._seconds else f"about {share:.2g} times this mesh's"
                lines.append(f"{level.name}: {cells} cells in the base mesh; its run takes {cost}")
            if self._seconds:
                lines.append(f"Together {in_words(total * self._seconds)} of running, and the time to make "
                             f"{'the mesh' if len(levels) == 2 else 'the meshes'}.")
            else:
                lines.append(f"Together about {total:.2g} times the run of this mesh, and the time to make "
                             f"{'the mesh' if len(levels) == 2 else 'the meshes'}.")
        except ms.StudyError as exc:
            problem = str(exc)[0].upper() + str(exc)[1:] + "."
        if not problem and not self._has_results:
            problem = "Run the project itself first: the study sets other meshes beside its result."
        self.preview.setText("\n".join([*lines, problem] if problem else lines))
        self._ready = not problem
        self.run_button.setEnabled(self._ready and not self._running)

    def set_running(self, running: bool, text: str = "") -> None:
        self._running = running
        self.run_button.setEnabled(self._ready and not running)
        self.stop_button.setVisible(running)
        self.kind.setEnabled(not running)
        self.ratio.setEnabled(not running)
        self.progress.setText(text)

    # --- what came of it ----------------------------------------------------------------------------------------

    def show_study(self, study: ms.Study | None, changed: Sequence = ()) -> None:
        self.study = study
        table = self.table
        table.clear()
        self.csv_button.setEnabled(study is not None)
        self.row_note.setText("")
        if study is None:
            table.setRowCount(0)
            table.setColumnCount(0)
            self.summary.setText("")
            self.notes.setText("No study has been made of this project yet.")
            return
        header, rows = study.header(), study.table()
        header = [text.replace(" (", "\n(").replace("mesh without", "mesh\nwithout") for text in header]
        header[0], header[-1] = "Quantity", "Verdict"
        table.setColumnCount(len(header))
        table.setRowCount(len(rows))
        table.setHorizontalHeaderLabels(header)
        for r, (cells, row) in enumerate(zip(rows, study.rows)):
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if 2 <= c < len(cells) - 1:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if c == len(cells) - 1 and row.verdict in VERDICT_COLOURS:
                    item.setForeground(QColor(VERDICT_COLOURS[row.verdict]))
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                if row.note:
                    item.setToolTip(row.note[0].upper() + row.note[1:] + ".")
                table.setItem(r, c, item)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(len(header) - 1, QHeaderView.ResizeMode.Stretch)
        if changed:
            named = ", ".join(d.what for d in list(changed)[:3]) + (" …" if len(changed) > 3 else "")
            lead = "The set-up has changed since this study was made"
            rest = f" ({named}): it is of the earlier set-up. Run it again."
            colour = VERDICT_COLOURS[ms.LOOK]
        else:
            lead, _colon, rest = study.summary().partition(": ")
            lead, rest = lead + ("." if rest else ""), (" " + rest[0].upper() + rest[1:]) if rest else ""
            colour = VERDICT_COLOURS.get(study.verdict, "")
        style = f' style="color: {colour};"' if colour else ""
        self.summary.setTextFormat(Qt.TextFormat.RichText)
        self.summary.setText(f"<b{style}>{escape(lead)}</b>{escape(rest)}")
        made = f"Made {study.made}. " if study.made else ""
        self.notes.setText(
            made + "Change: from the second finest to the finest mesh. Order, the value on a mesh without end and the "
            "uncertainty of this mesh's value need three meshes (grid convergence index, Celik et al. 2008). "
            + (ms.DATUM_NOTE + " " if any(row.by_datum for row in study.rows) else "")
            + "Click a row to read what is said about it."
        )

    def _show_note(self, index: int) -> None:
        """Under the table: what is said about the number of the row that was clicked."""
        rows = self.study.rows if self.study is not None else []
        if not 0 <= index < len(rows):
            self.row_note.setText("")
            return
        row = rows[index]
        said = row.note or {
            "converging": "the changes shrink as the mesh gets finer, at the order shown",
            "": "not judged: it describes the meshes, not the result",
        }.get(row.behaviour, "")
        self.row_note.setText(f"<b>{escape(row.label)}:</b> {escape(said)}." if said else "")

    def save_table(self, path: Path | None = None) -> Path | None:
        if self.study is None:
            return None
        if path is None:
            name, _ = QFileDialog.getSaveFileName(self, "Save the table", "mesh-sensitivity.csv",
                                                  "CSV for a spreadsheet (*.csv)")  # fmt: skip
            if not name:
                return None
            path = Path(name)
        try:
            return self.study.write_csv(path)
        except OSError as exc:
            QMessageBox.critical(self, "Mesh sensitivity", f"The table could not be saved: {exc}")
            return None
