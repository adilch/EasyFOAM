"""The colours of the results: which map, and which range of values it covers."""

from __future__ import annotations

from collections.abc import Mapping

from PySide6.QtCore import QSize, Signal
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import QComboBox, QFormLayout, QHBoxLayout, QLabel, QPushButton, QWidget

from easyfoam.gui.icons import icon
from easyfoam.gui.layout import FoldingGroup
from easyfoam.gui.widgets import FloatEdit
from easyfoam.quantities import Quantity

#: colour maps on offer, by their name in Matplotlib
MAPS = {
    "turbo": "Rainbow",
    "viridis": "Viridis (colour-blind safe)",
    "cividis": "Cividis (colour-blind safe)",
    "Blues": "Blues, light to dark",
    "coolwarm": "Blue to red",
    "Greys": "Greys, for printing",
}
DEFAULT_MAP = "turbo"
Range = tuple[float, float]
_swatches: dict[str, QIcon] = {}


def swatch(name: str, width: int = 54, height: int = 12) -> QIcon:
    """A small picture of a colour map, from its lowest colour to its highest."""
    if name not in _swatches:
        import numpy as np
        from pyvista.plotting.colors import get_cmap_safe

        row = (np.asarray(get_cmap_safe(name)(np.linspace(0.0, 1.0, width))) * 255).astype(np.uint8)
        pixels = np.ascontiguousarray(np.repeat(row[np.newaxis, :, :4], height, axis=0))
        image = QImage(pixels.data, width, height, 4 * width, QImage.Format.Format_RGBA8888).copy()
        _swatches[name] = QIcon(QPixmap.fromImage(image))
    return _swatches[name]


def tidy(value: float) -> float:
    """A value as it is shown in the box, so that what is kept is what is read."""
    return float(f"{value:.4g}")


class ColourScale(FoldingGroup):
    """Choose the colour map and the range of values it covers.

    The range follows what is shown until a number is typed or the range is fixed; a fixed range belongs to its
    quantity and stays the same for every saved time, which is what makes two times comparable.
    """

    changed = Signal()  # draw again
    map_chosen = Signal(str)
    ranges_changed = Signal()  # a fixed range was set or released
    whole_run_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Colours", "results.colours", parent=parent)
        self._ranges: dict[str, Range] = {}  # the fixed ranges, by field
        self._field = ""
        self._quiet = False

        self.map = QComboBox()
        self.map.setIconSize(QSize(54, 12))
        for key, label in MAPS.items():
            self.map.addItem(swatch(key), label, key)
        self.map.setToolTip(
            "Viridis and Cividis read the same for people who see colours differently, and they stay in order "
            "when printed in grey."
        )
        self.fixed = QComboBox()
        self.fixed.addItem("Fits what is shown", False)
        self.fixed.addItem("Fixed for every time", True)
        self.fixed.setToolTip(
            "Fits: the colours run from the lowest to the highest value on screen, so the same colour can mean "
            "another value at another time. Fixed: a colour always means the same value."
        )
        self.low, self.high = FloatEdit(0.0, digits=4, unit=""), FloatEdit(1.0, digits=4, unit="")
        self.low.setToolTip("The value of the lowest colour. Typing one fixes the range.")
        self.high.setToolTip("The value of the highest colour. Typing one fixes the range.")
        self.unit = QLabel()
        ends = QHBoxLayout()
        ends.addWidget(self.low, 1)
        ends.addWidget(QLabel("to"))
        ends.addWidget(self.high, 1)
        ends.addWidget(self.unit)
        self.whole_run = QPushButton(icon("scan"), " Fit to the whole run")
        self.whole_run.setToolTip("Look at every saved time and fix the range so that it covers them all.")

        form = QFormLayout()
        form.addRow("Colour map", self.map)
        form.addRow("Range", self.fixed)
        form.addRow("Values from", ends)
        form.addRow(self.whole_run)
        self.setLayout(form)

        self.map.currentIndexChanged.connect(self._map_changed)
        self.fixed.currentIndexChanged.connect(self._mode_changed)
        self.low.changed.connect(self._typed)
        self.high.changed.connect(self._typed)
        self.whole_run.clicked.connect(lambda _checked=False: self.whole_run_requested.emit())
        self._summary()

    # -- what is chosen
    def colour_map(self) -> str:
        return self.map.currentData()

    def choose_map(self, name: str) -> None:
        """Show the map used last time, without drawing."""
        self._quiet = True
        self.map.setCurrentIndex(max(0, self.map.findData(name)))
        self._quiet = False
        self._summary()

    def range(self) -> Range | None:
        """The fixed range of the quantity shown, lowest first, or ``None`` when it fits what is shown."""
        chosen = self._ranges.get(self._field)
        return (min(chosen), max(chosen)) if chosen else None

    def ranges(self) -> dict[str, Range]:
        return dict(self._ranges)

    def set_ranges(self, ranges: Mapping[str, Range]) -> None:
        """The ranges fixed earlier in this project."""
        self._ranges = {field: (float(low), float(high)) for field, (low, high) in ranges.items()}
        self._show()

    def set_quantity(self, quantity: Quantity | None) -> None:
        """The quantity on screen: each has a range of its own."""
        self._field = quantity.field if quantity else ""
        unit = quantity.unit if quantity else ""
        self.unit.setText(unit)
        self.unit.setVisible(bool(unit))
        for edit in (self.low, self.high):
            edit.set_unit(unit)
        self.setEnabled(bool(quantity))
        self._show()

    def fix(self, low: float, high: float) -> None:
        """Keep this range for the quantity shown."""
        if not self._field:
            return
        self._ranges[self._field] = (tidy(low), tidy(high))
        self._show()
        self.ranges_changed.emit()
        self.changed.emit()

    def show_fitted(self, fitted: Range | None) -> None:
        """The range the view has fitted to what it shows; it is what a fixed range starts from."""
        if fitted is None or self._field in self._ranges:
            return
        self._quiet = True
        self.low.set_value(tidy(fitted[0]))
        self.high.set_value(tidy(fitted[1]))
        self._quiet = False

    # -- the user's side
    def _show(self) -> None:
        chosen = self._ranges.get(self._field)
        self._quiet = True
        self.fixed.setCurrentIndex(1 if chosen else 0)
        if chosen:
            self.low.set_value(chosen[0])
            self.high.set_value(chosen[1])
        self._quiet = False
        self._summary()

    def _summary(self) -> None:
        name = MAPS[self.colour_map()].split(" (")[0].split(",")[0]
        self.set_note(name.lower() + (", fixed range" if self._field in self._ranges else ""))

    def _map_changed(self, _index: int) -> None:
        self._summary()
        if not self._quiet:
            self.map_chosen.emit(self.colour_map())
            self.changed.emit()

    def _mode_changed(self, _index: int) -> None:
        if self._quiet or not self._field:
            return
        if self.fixed.currentData():
            self.fix(self.low.value(), self.high.value())
            return
        self._ranges.pop(self._field, None)
        self._summary()
        self.ranges_changed.emit()
        self.changed.emit()

    def _typed(self, _value: float) -> None:
        if not self._quiet:
            self.fix(self.low.value(), self.high.value())
