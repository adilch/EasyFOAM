"""Scenarios in the window: the dialog that makes one, and the one that sets their results side by side."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from easyfoam import scenarios as sc
from easyfoam.gui import style
from easyfoam.gui.icons import icon
from easyfoam.gui.style import set_primary
from easyfoam.gui.widgets import plain_numbers

LINE_COLOURS = ("#1f77b4", "#d62728", "#2ca02c", "#9467bd", "#ff7f0e", "#17becf", "#8c564b", "#e377c2")
ALONG = (  # what can be drawn along the channel: label, attribute of the long section, unit
    ("Water level", "water_level", "m"),
    ("Depth", "depth", "m"),
    ("Mean velocity", "velocity", "m/s"),
    ("Froude number", "froude", ""),
    ("Total head", "total_head", "m"),
    ("Discharge", "discharge", "m³/s"),
)
NOTABLE = 0.02  # a change larger than this is set in bold
NOT_RESULTS = ("cells", "reached")  # the size of the mesh and how far a run went: said, not set in bold


def _hint(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setStyleSheet("color: gray;")
    return label


class NewScenarioDialog(QDialog):
    """The name of a new scenario, and whether the mesh goes along."""

    def __init__(self, taken: Sequence[str], has_mesh: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("New scenario")
        self.setWindowIcon(icon("result-scenario"))
        self._taken = {name.lower() for name in taken}
        self.name = QLineEdit()
        self.name.setPlaceholderText("for example: gate-0.15  or  with-baffles")
        self.with_mesh = QCheckBox("Take the mesh along")
        self.with_mesh.setChecked(has_mesh)
        self.with_mesh.setEnabled(has_mesh)
        self.with_mesh.setToolTip(
            "For a scenario that changes a discharge, a water level or a roughness, the mesh stays the same: take it "
            "along and run at once. Leave it behind when the geometry or the mesh changes."
        )
        self.note = _hint("")
        form = QFormLayout()
        form.addRow("Name", self.name)
        form.addRow("", self.with_mesh)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok.setText("Make the scenario")
        set_primary(self.ok)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(_hint(
            "A scenario is a copy of this set-up, kept beside it in the project folder. Change in it what differs "
            "(a gate opening, a discharge, a row of baffles), run it, and compare the results side by side."
        ))
        layout.addLayout(form)
        layout.addWidget(self.note)
        layout.addWidget(self.buttons)
        self.name.textChanged.connect(self._check)
        self._check()
        self.setMinimumWidth(460)

    def folder(self) -> str:
        return sc.folder_name(self.name.text())

    def _check(self) -> None:
        folder = self.folder()
        problem = ""
        if not folder:
            problem = "Give the scenario a name."
        elif folder.lower() == sc.BASE:
            problem = f"“{sc.BASE}” is what the project itself is called."
        elif folder.lower() in self._taken:
            problem = f"There is a scenario called “{folder}” already."
        self.ok.setEnabled(not problem)
        typed = self.name.text().strip()
        self.note.setText(problem or (f"Its folder will be called “{folder}”." if folder != typed else ""))


class CompareDialog(QDialog):
    """The key numbers of scenarios side by side, what differs in their set-up, and their long sections overlaid."""

    report_requested = Signal()

    def __init__(self, cases: Sequence[sc.Case], reload: Callable[[], Sequence[sc.Case]] | None = None,
                 parent: QWidget | None = None, plots: bool = True) -> None:  # fmt: skip
        super().__init__(parent)
        self.setWindowTitle("Compare scenarios")
        self.setWindowIcon(icon("result-compare"))
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self._cases = list(cases)
        self._reload = reload
        self.compared: sc.Compared | None = None

        self.chosen = QListWidget()
        self.chosen.setToolTip("Tick the scenarios to compare.")
        self.chosen.setMaximumHeight(120)
        self.reference = QComboBox()
        self.reference.setToolTip("The scenario the others are compared with: their changes are from this one.")
        self.table = QTableWidget()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.setup = QTableWidget()
        self.setup.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setup.setAlternatingRowColors(True)
        self.setup.verticalHeader().setVisible(False)
        self.setup_note = _hint("")
        self.note = _hint("")

        self.along = QComboBox()
        for label, _name, unit in ALONG:
            self.along.addItem(f"{label} [{unit}]" if unit else label)
        self.plot = None
        if plots:
            try:
                import pyqtgraph as pg

                colours = style.colours()
                self.plot = pg.PlotWidget(background=colours["plot_bg"])
                self.plot.showGrid(x=True, y=True, alpha=0.25)
                self.plot.setLabel("bottom", "Chainage [m]")
                plain_numbers(self.plot)
            except ImportError:  # no plots without pyqtgraph: the tables remain
                self.plot = None
        self.along_note = _hint("")

        self.tabs = QTabWidget()
        self.tabs.addTab(self.table, "Key numbers")
        setup_page = QWidget()
        setup_layout = QVBoxLayout(setup_page)
        setup_layout.setContentsMargins(0, 6, 0, 0)
        setup_layout.addWidget(self.setup_note)
        setup_layout.addWidget(self.setup, 1)
        self.tabs.addTab(setup_page, "What differs in the set-up")
        along_page = QWidget()
        along_layout = QVBoxLayout(along_page)
        along_layout.setContentsMargins(0, 6, 0, 0)
        row = QHBoxLayout()
        row.addWidget(QLabel("Along the channel:"))
        row.addWidget(self.along)
        row.addStretch(1)
        along_layout.addLayout(row)
        if self.plot is not None:
            along_layout.addWidget(self.plot, 1)
        along_layout.addWidget(self.along_note)
        self.tabs.addTab(along_page, "Along the channel")

        self.csv_button = QPushButton(icon("save"), " Save the table…")
        self.csv_button.setToolTip("The key numbers as a CSV file, for a spreadsheet.")
        self.report_button = QPushButton(icon("file-text"), " Write a comparison report…")
        self.report_button.setToolTip("What differs in the set-up, the key numbers and the plot along the channel, as a "
                                      "web page or a PDF.")  # fmt: skip
        self.reload_button = QPushButton(icon("refresh-cw"), " Read again")
        self.reload_button.setToolTip("Read the results again, after a scenario has run further.")
        self.reload_button.setVisible(reload is not None)
        close = QPushButton("Close")
        close.clicked.connect(self.close)

        top = QHBoxLayout()
        left = QVBoxLayout()
        left.addWidget(QLabel("Scenarios"))
        left.addWidget(self.chosen)
        top.addLayout(left, 2)
        right = QFormLayout()
        right.addRow("Changes are from", self.reference)
        right.addRow(self.note)
        top.addLayout(right, 3)
        buttons = QHBoxLayout()
        buttons.addWidget(self.csv_button)
        buttons.addWidget(self.report_button)
        buttons.addWidget(self.reload_button)
        buttons.addStretch(1)
        buttons.addWidget(close)
        head = QWidget()
        head.setLayout(top)
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(head)
        split.addWidget(self.tabs)
        split.setStretchFactor(1, 1)
        layout = QVBoxLayout(self)
        layout.addWidget(split, 1)
        layout.addLayout(buttons)
        self.resize(980, 680)

        self.chosen.itemChanged.connect(lambda _item: self._choice_changed())
        self.reference.currentIndexChanged.connect(lambda _i: self._fill())
        self.along.currentIndexChanged.connect(lambda _i: self._draw())
        self.csv_button.clicked.connect(lambda: self.save_table())
        self.report_button.clicked.connect(self.report_requested)
        self.reload_button.clicked.connect(self.read_again)
        self._list_cases()

    # --- which scenarios ---------------------------------------------------------------------------------------

    def _list_cases(self, ticked: set[str] | None = None, reference: str | None = None) -> None:
        self.chosen.blockSignals(True)
        self.chosen.clear()
        for case in self._cases:
            run = not case.note.startswith("not run")
            item = QListWidgetItem(case.name + ("" if run else "   (not run yet)"))
            item.setData(Qt.ItemDataRole.UserRole, case.name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            on = run if ticked is None else case.name in ticked
            item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
            self.chosen.addItem(item)
        self.chosen.blockSignals(False)
        self._choice_changed(reference)

    def cases(self) -> list[sc.Case]:
        """The scenarios that are ticked, the reference first."""
        ticked = {self.chosen.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.chosen.count())
                  if self.chosen.item(i).checkState() == Qt.CheckState.Checked}  # fmt: skip
        picked = [case for case in self._cases if case.name in ticked]
        first = self.reference.currentData()
        return sorted(picked, key=lambda case: case.name != first)  # stable: the reference first, the rest in order

    def _choice_changed(self, reference: str | None = None) -> None:
        ticked = [self.chosen.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.chosen.count())
                  if self.chosen.item(i).checkState() == Qt.CheckState.Checked]  # fmt: skip
        before = reference or self.reference.currentData()
        self.reference.blockSignals(True)
        self.reference.clear()
        for name in ticked:
            self.reference.addItem(name, name)
        if before in ticked:
            self.reference.setCurrentIndex(ticked.index(before))
        self.reference.blockSignals(False)
        self._fill()

    def read_again(self) -> None:
        if self._reload is None:
            return
        ticked = {case.name for case in self.cases()}
        had_run = {case.name for case in self._cases if not case.note.startswith("not run")}
        reference = self.reference.currentData()
        self._cases = list(self._reload())
        # what is new, or has run in the meantime, joins the comparison
        ticked |= {case.name for case in self._cases if case.name not in had_run and not case.note.startswith("not run")}
        self._list_cases(ticked, reference)

    # --- what is shown -----------------------------------------------------------------------------------------

    def _fill(self) -> None:
        cases = self.cases()
        enough = len(cases) >= 2
        self.csv_button.setEnabled(enough)
        self.report_button.setEnabled(enough)
        notes = [f"{case.name}: {case.note}." for case in cases if case.note]
        if not enough and len(self._cases) >= 2:
            notes.insert(0, "Tick two scenarios or more to compare them.")
        elif not enough:
            notes.insert(0, "There is one scenario only: make another with File > Scenarios.")
        self.note.setText("  ".join(notes))
        self.compared = sc.compare(cases) if cases else None
        self._fill_numbers()
        self._fill_setup(cases)
        self._draw()

    def _fill_numbers(self) -> None:
        table = self.table
        table.clear()
        if self.compared is None:
            table.setRowCount(0)
            table.setColumnCount(0)
            return
        header, rows = self.compared.header(), self.compared.table()
        header[0] = "Quantity"
        table.setColumnCount(len(header))
        table.setRowCount(len(rows))
        table.setHorizontalHeaderLabels(header)
        for r, (cells, row) in enumerate(zip(rows, self.compared.rows)):
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if c >= 2:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if c >= 4 and c % 2 == 0:  # a change: bold when it is more than a few percent
                    change = row.change((c - 2) // 2)
                    if change is not None and abs(change) > NOTABLE and row.key not in NOT_RESULTS:
                        font = item.font()
                        font.setBold(True)
                        item.setFont(font)
                    elif change is not None:
                        item.setForeground(QColor("gray"))
                table.setItem(r, c, item)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)

    def _fill_setup(self, cases: Sequence[sc.Case]) -> None:
        table = self.setup
        table.clear()
        rows: dict[str, list[str]] = {}
        if len(cases) >= 2:
            first = cases[0]
            for index, case in enumerate(cases[1:], start=1):
                for d in sc.differences(first.project, case.project):
                    row = rows.setdefault(d.what, [""] * len(cases))
                    row[0], row[index] = d.first, d.second
        table.setColumnCount(1 + len(cases))
        table.setRowCount(len(rows))
        table.setHorizontalHeaderLabels(["Setting", *(case.name for case in cases)])
        for r, (what, values) in enumerate(rows.items()):
            table.setItem(r, 0, QTableWidgetItem(what))
            for c, value in enumerate(values, start=1):
                table.setItem(r, c, QTableWidgetItem(value or values[0]))  # not listed: the same as the first
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        if len(cases) < 2:
            self.setup_note.setText("")
        elif not rows:
            self.setup_note.setText("The set-ups are the same: only the results can differ (another mesh, or a run "
                                    "that went on longer).")  # fmt: skip
        else:
            self.setup_note.setText(f"{len(rows)} setting(s) differ from {cases[0].name}.")

    def drawn(self) -> list[str]:
        """The scenarios with a line in the plot along the channel."""
        return [case.name for case in self.cases() if case.long is not None]

    def _draw(self) -> None:
        cases = [case for case in self.cases() if case.long is not None]
        label, name, unit = ALONG[self.along.currentIndex()]
        if not cases:
            self.along_note.setText("A plot along the channel needs free-surface results (a long section) in at least "
                                    "one of the scenarios.")  # fmt: skip
        else:
            self.along_note.setText("Sections averaged over the last saved times of each run. The bed is that of "
                                    f"{cases[0].name}.")  # fmt: skip
        if self.plot is None:
            return
        import pyqtgraph as pg

        item = self.plot.getPlotItem()
        item.clear()
        if item.legend is not None:
            item.legend.scene().removeItem(item.legend)
            item.legend = None
        if not cases:
            return
        item.addLegend(offset=(-10, 10))
        item.setLabel("left", f"{label} [{unit}]" if unit else label)
        if name in ("water_level", "total_head"):
            first = cases[0].long
            item.plot(first.chainage, first.bed, pen=pg.mkPen("#8d6e4a", width=2), name="bed",
                      fillLevel=float(min(first.bed.min(), 0.0)), brush=pg.mkBrush(141, 110, 74, 70))  # fmt: skip
        for index, case in enumerate(cases):
            pen = pg.mkPen(LINE_COLOURS[index % len(LINE_COLOURS)], width=2)
            item.plot(case.long.chainage, getattr(case.long, name), pen=pen, name=case.name)
        if name == "froude":
            item.addItem(pg.InfiniteLine(1.0, angle=0, pen=pg.mkPen("#888", style=Qt.PenStyle.DashLine)))

    # --- what is saved -----------------------------------------------------------------------------------------

    def save_table(self, path: Path | None = None) -> Path | None:
        if self.compared is None or len(self.compared.names) < 2:
            return None
        if path is None:
            start = self._cases[0].path / "scenarios-compared.csv"
            name, _ = QFileDialog.getSaveFileName(self, "Save the table", str(start), "CSV for a spreadsheet (*.csv)")
            if not name:
                return None
            path = Path(name)
        try:
            return self.compared.write_csv(path)
        except OSError as exc:
            QMessageBox.critical(self, "Compare scenarios", f"The table could not be saved: {exc}")
            return None

    def figure(self) -> bytes | None:
        """The plot along the channel as a PNG picture, drawn light for printing; None if there is nothing drawn."""
        if self.plot is None or not self.drawn():
            return None
        from pyqtgraph.exporters import ImageExporter
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice

        light, now = style.colours("light"), style.colours()
        item = self.plot.getPlotItem()

        def paint(colours: dict) -> None:
            self.plot.setBackground(colours["plot_bg"])
            for name in ("left", "bottom"):
                item.getAxis(name).setPen(colours["plot_fg"])
                item.getAxis(name).setTextPen(colours["plot_fg"])
            if item.legend is not None:
                item.legend.setLabelTextColor(colours["plot_fg"])
                for _sample, text in item.legend.items:
                    text.setText(text.text)

        paint(light)
        try:
            exporter = ImageExporter(item)
            exporter.parameters()["width"] = 1400
            picture = exporter.export(toBytes=True)
        finally:
            paint(now)
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        picture.save(buffer, "PNG")
        return bytes(data)

    def along_title(self) -> str:
        label, _name, unit = ALONG[self.along.currentIndex()]
        return f"{label} along the channel" + (f" [{unit}]" if unit else "")
