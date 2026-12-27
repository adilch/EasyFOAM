"""The dialog that asks how an animation of the results is saved: which saved times, how fast, how sharp, where."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from easyfoam import movie
from easyfoam.gui.icons import icon
from easyfoam.gui.style import set_primary

MANY_FRAMES = 400  # more than this takes long to write and makes a large file: the dialog says so


@dataclass
class AnimationSettings:
    path: Path
    times: list[float]
    fps: float = 10.0
    scale: int = 1  # 1: as on screen; 2: twice as many pixels each way
    fix_colours: bool = True  # the same colour for the same value in every frame


class AnimationDialog(QDialog):
    """Which saved times to animate, how fast and how sharp, and the file to save."""

    def __init__(self, times: Sequence[float], default: Path, label=lambda t: f"{t:g} s", colours_fixed: bool = False,
                 parent: QWidget | None = None) -> None:  # fmt: skip
        super().__init__(parent)
        self.setWindowTitle("Save animation")
        self.setWindowIcon(icon("result-film"))
        self._times = list(times)
        self.kind = QComboBox()
        self.kind.addItem("Video (MP4): small, plays everywhere", ".mp4")
        self.kind.addItem("Animated picture (GIF): plays in e-mails and documents", ".gif")
        self.video = movie.mp4_ready()
        if not self.video:  # no encoder on this computer: say why, and offer what works
            self.kind.model().item(0).setEnabled(False)
            self.kind.setItemData(0, movie.MP4_HINT[0].upper() + movie.MP4_HINT[1:] + ".", Qt.ItemDataRole.ToolTipRole)
            self.kind.setCurrentIndex(1)
        self.first, self.last = QComboBox(), QComboBox()
        for combo in (self.first, self.last):
            for t in self._times:
                combo.addItem(label(t), t)
        self.last.setCurrentIndex(max(0, len(self._times) - 1))
        self.every = QSpinBox()
        self.every.setRange(1, max(1, len(self._times)))
        self.every.setToolTip("2 shows every second saved time: half as many pictures, and twice as fast to write.")
        self.fps = QDoubleSpinBox()
        self.fps.setRange(1.0, movie.MOST_FPS)
        self.fps.setDecimals(0)
        self.fps.setValue(10.0)
        self.fps.setToolTip("How many saved times are shown each second when the animation plays.")
        self.sharp = QComboBox()
        self.sharp.addItem("As on screen", 1)
        self.sharp.addItem("Twice as sharp (four times the file)", 2)
        self.fix_colours = QCheckBox("The same colours in every picture")
        self.fix_colours.setChecked(True)
        self.fix_colours.setToolTip(
            "Fits the colour scale to the whole run first, so a value keeps its colour from start to end. "
            "Without it each picture stretches the colours over what it shows, and they flicker."
        )
        if colours_fixed:  # the range is set already: nothing to choose
            self.fix_colours.setEnabled(False)
            self.fix_colours.setToolTip("The colour scale has a fixed range (Colours): it stays as it is.")
        self.path = QLineEdit(str(Path(default).with_suffix(self.kind.currentData())))
        browse = QPushButton(icon("folder-open"), "")
        browse.setToolTip("Choose where to save it")
        browse.clicked.connect(self._browse)
        where = QHBoxLayout()
        where.addWidget(self.path, 1)
        where.addWidget(browse)
        self.note = QLabel("")
        self.note.setWordWrap(True)
        self.note.setStyleSheet("color: gray;")

        form = QFormLayout()
        form.addRow("Save as", self.kind)
        form.addRow("From", self.first)
        form.addRow("To", self.last)
        form.addRow("Every", self.every)
        form.addRow("Pictures a second", self.fps)
        form.addRow("Sharpness", self.sharp)
        form.addRow(self.fix_colours)
        form.addRow("File", where)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        self.save = self.buttons.button(QDialogButtonBox.StandardButton.Save)
        set_primary(self.save)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("The 3D view is saved as it is set now (quantity, view, colours), at every saved time chosen."))
        layout.addLayout(form)
        layout.addWidget(self.note)
        layout.addWidget(self.buttons)
        self.setMinimumWidth(520)

        self.kind.currentIndexChanged.connect(self._kind_chosen)
        for combo in (self.first, self.last):
            combo.currentIndexChanged.connect(self._update)
        self.every.valueChanged.connect(self._update)
        self.fps.valueChanged.connect(self._update)
        self._update()

    def _browse(self) -> None:
        kinds = ";;".join(text for ending, text in movie.FORMATS.items() if ending != ".mp4" or self.video)
        name, _kind = QFileDialog.getSaveFileName(self, "Save animation", self.path.text(), kinds)
        if not name:
            return
        self.path.setText(name)
        index = self.kind.findData(Path(name).suffix.lower())
        if index >= 0 and self.kind.model().item(index).isEnabled():
            self.kind.setCurrentIndex(index)
        else:
            self._kind_chosen()

    def _kind_chosen(self, *_args) -> None:
        """The ending of the file follows what is saved."""
        if self.path.text().strip():
            self.path.setText(str(Path(self.path.text().strip()).with_suffix(self.kind.currentData())))
        self._update()

    def times(self) -> list[float]:
        first, last = self.first.currentData(), self.last.currentData()
        if first is None or last is None:
            return []
        return movie.chosen_times(self._times, min(first, last), max(first, last), self.every.value())

    def _update(self, *_args) -> None:
        count = len(self.times())
        lasts = movie.seconds(count, self.fps.value())
        text = f"{count} pictures: plays for {lasts:.3g} s."
        if count < 2:
            text = "Choose at least two saved times."
        elif count > MANY_FRAMES:
            text += " That many take a while to write; “Every 2” or more makes it shorter."
        elif self.kind.currentData() == ".gif" and count * self.sharp.currentData() ** 2 > 150:
            text += " A GIF this long is a large file: a video is much smaller."
        self.note.setText(text)
        self.save.setEnabled(count >= 2)

    def settings(self) -> AnimationSettings:
        path = Path(self.path.text().strip()).with_suffix(self.kind.currentData())
        return AnimationSettings(path, self.times(), float(self.fps.value()), int(self.sharp.currentData()),
                                 self.fix_colours.isEnabled() and self.fix_colours.isChecked())  # fmt: skip
