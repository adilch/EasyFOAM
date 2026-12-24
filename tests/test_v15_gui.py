"""v0.15 in the window: errors that are shown and logged, failed runs that are explained and repaired, readable results
and a colour scale that can be set."""

import json
import sys

import numpy as np
import pytest

pytest.importorskip("PySide6")

from easyfoam import problems  # noqa: E402
from easyfoam.examples import EXAMPLES, weir  # noqa: E402
from easyfoam.failures import Explanation, Fix, Hint  # noqa: E402
from easyfoam.foam.logparser import LogParser  # noqa: E402
from easyfoam.pipeline import JobResult  # noqa: E402
from easyfoam.quantities import quantity  # noqa: E402

pytestmark = pytest.mark.gui


@pytest.fixture()
def state(tmp_path, monkeypatch):
    path = tmp_path / "state.json"
    monkeypatch.setenv("EASYFOAM_STATE_FILE", str(path))
    return path


@pytest.fixture()
def window(qapp, tmp_path, state):
    from easyfoam.gui.main_window import MainWindow

    weir("weir").save(tmp_path / "case")
    w = MainWindow(enable_3d=False, detect=False)
    w.notify = lambda *args, **kw: None
    w.resize(1520, 900)
    w.show()
    w.open_project(tmp_path / "case")
    qapp.processEvents()
    yield w
    w.close()


# --- errors ---------------------------------------------------------------------------------------------------------


@pytest.fixture()
def watch(qapp, tmp_path, monkeypatch):
    from easyfoam.gui.crash import Watch

    monkeypatch.setattr(sys, "excepthook", lambda *_: None)  # what Watch hands errors on to: keep the tests quiet
    w = Watch(tmp_path / "logs")
    assert w.install() is None
    yield w
    if w.dialog is not None:
        w.dialog.close()
    w.remove()


def test_an_error_in_a_button_is_shown_once_logged_and_the_project_saved(qapp, watch, window):
    from PySide6.QtWidgets import QPushButton

    window.watch, watch.window = watch, window
    window.project.run.end_time = 77
    button = QPushButton()
    button.clicked.connect(lambda: {}["nothing here"])
    for _ in range(12):
        button.click()
    qapp.processEvents()
    assert watch.dialog is not None and watch.dialog.isVisible()
    text = watch.dialog.report.toPlainText()
    assert "KeyError: 'nothing here'" in text and "EasyFOAM" in text and "Traceback" in text
    assert json.loads((window.case_dir / "easyfoam.json").read_text(encoding="utf-8"))["run"]["end_time"] == 77
    log = problems.log_path().read_text(encoding="utf-8")
    assert log.count("Traceback") == 1 and "10 times so far" in log
    watch.dialog.copy_report()
    assert qapp.clipboard().text() == text
    watch.dialog.carry_on.click()
    qapp.processEvents()
    assert watch.dialog is None


def test_the_user_can_report_a_problem_without_an_error(qapp, watch, window, monkeypatch):
    from easyfoam.gui import crash

    opened = []
    monkeypatch.setattr(crash.QDesktopServices, "openUrl", staticmethod(lambda url: opened.append(url.toString()) or True))
    window.watch, watch.window = watch, window
    window.report_problem_action.trigger()
    text = watch.dialog.report.toPlainText()
    assert "interFoam" in text and "1 shape" in text and str(window.case_dir) not in text
    watch.dialog.github.click()
    assert opened and opened[0].startswith(problems.NEW_ISSUE) and "copied" in watch.dialog.hint.text()


def test_the_crash_of_the_last_session_is_told_at_the_start(qapp, tmp_path):
    from easyfoam.gui.crash import Watch

    (tmp_path / "crash-1.txt").write_text("Windows fatal exception: access violation\n\nThread 0x1:\n  File \"x.py\"\n",
                                          encoding="utf-8")  # fmt: skip
    w = Watch(tmp_path)
    try:
        crashed = w.install()
        assert "access violation" in crashed.title
        w.show_crash(crashed)
        assert "access violation" in w.dialog.report.toPlainText()
        w.dialog.close()
    finally:
        w.remove()
    assert not list(tmp_path.glob("crash-*"))


# --- failed runs ----------------------------------------------------------------------------------------------------


def result(code=136, step="interFoam", tail=("#1  Foam::sigFpe::sigHandler(int)",)):
    return JobResult(False, code, step, False, LogParser(), list(tail))


def test_a_failed_run_is_explained_and_one_button_repairs_it(qapp, window, monkeypatch):
    started = []
    monkeypatch.setattr(window, "run_solver", lambda: started.append(window.project.run.max_courant))
    window.project.run.max_courant = 40.0
    window._load_panels()
    window._set_failure(window._explain("run", result(), window.case_dir))
    assert window.explain_action.isEnabled() and "blew up" in window.run_panel.status.text()
    window.explain_action.trigger()
    dialog = window.failure_dialog
    assert dialog.isVisible() and dialog.do.text() == "Change it and run again"
    choice = dialog.choices[0]
    choice.box.click()  # nothing ticked: nothing to change
    assert not dialog.do.isEnabled() and not dialog.only.isEnabled()
    choice.box.click()
    dialog.do.click()
    qapp.processEvents()
    assert started == [0.5] and not dialog.isVisible()
    assert json.loads((window.case_dir / "easyfoam.json").read_text(encoding="utf-8"))["run"]["max_courant"] == 0.5
    assert window.failure is None and not window.explain_action.isEnabled()
    window.undo()
    assert window.project.run.max_courant == 40.0  # one step back takes the repair away again


def test_what_was_typed_just_before_the_repair_is_a_step_of_its_own(window):
    window.project.run.max_courant = 40.0
    window._project_changed()
    window._set_failure(window._explain("run", result(), window.case_dir))
    window.apply_fixes(window.failure.fixes)
    window.undo()
    assert window.project.run.max_courant == 40.0


def test_the_log_of_the_failed_step_is_read_and_the_tail_where_there_is_none(window):
    said = "--> FOAM FATAL ERROR:\nNo surfaces specified/found for entry: pier.stl\nFOAM exiting\n"
    (window.case_dir / "log.surfaceFeatureExtract").write_text(said, encoding="utf-8")
    assert window._explain("mesh", result(1, "surfaceFeatureExtract", ()), window.case_dir).key == "file"
    assert window._explain("mesh", result(1, None, ("WSL_E_DISTRO_NOT_FOUND",)), window.case_dir).key == "openfoam"
    assert window._explain("tracer test", result(), window.case_dir).fixes == []  # its settings are not the project's


def test_the_dialog_leads_to_where_things_are_changed(qapp, state, window):
    from easyfoam.gui.failure import FailureDialog

    found = Explanation("x", "Title", "Text", [Fix("Do this", lambda p: None, likely=False)],
                        [Hint("Look at the bed", "Geometry"), Hint("Tell us", "report", "Report it…"), Hint("Think")], "mesh")  # fmt: skip
    dialog = FailureDialog(found, window)
    went = []
    dialog.go.connect(went.append)
    assert [b.text() for b in dialog.links] == ["Go to Geometry", "Report it…"]
    assert not dialog.do.isEnabled() and dialog.close_button.isDefault()  # nothing is ticked that may not be the reason
    dialog.links[0].click()
    assert went == ["Geometry"]
    window.steps.setCurrentRow(4)
    window._look_into("Geometry")
    assert window.current_step() == "Geometry"
    plain = FailureDialog(Explanation("mesh-incomplete", "T", "t", again="mesh"), window)
    assert plain.offers and plain.do.text() == "Make the mesh again" and plain.do.isEnabled()
    assert not FailureDialog(Explanation("unknown", "T", "t", hints=[Hint("x")]), window).offers


# --- results --------------------------------------------------------------------------------------------------------


def test_the_list_of_results_reads_like_a_table_of_quantities(window):
    panel = window.results_panel
    panel.set_available([0.0, 0.5], ["rAU", "p_rgh", "alpha.water", "U", "p", "yPlus"])
    shown = [panel.field.itemText(i) for i in range(panel.field.count())]
    assert shown[:3] == ["Velocity [m/s]", "Pressure [Pa]", "Water fraction"]
    assert shown[-2:] == ["", "Solver's own (rAU)"]  # after a line
    assert panel.selection()["field"] == "U" and panel.time.currentText() == "0.5 s"
    panel.select_field("p", "slice")
    assert panel.selection()["field"] == "p" and "OpenFOAM" in panel.field.toolTip()
    panel.field.setCurrentIndex(panel.field.findData("yPlus"))
    assert panel.selection()["mode"] == "surface"  # it exists on the walls only
    window.steps.setCurrentRow(5)
    assert window._view_title() == "Wall distance y+, on the surfaces at 0.5 s"


def test_the_range_of_the_colours_can_be_fixed_and_is_remembered(qapp, window, tmp_path):
    from easyfoam.gui import state as remembered

    panel = window.results_panel
    colours = panel.colours
    drawn = []
    panel.view_changed.connect(lambda: drawn.append(colours.range()))
    panel.set_available([0.0, 0.5], ["U", "p"])
    assert colours.range() is None and colours.unit.text() == "m/s"
    colours.show_fitted((0.0123456, 2.98765))
    assert (colours.low.value(), colours.high.value()) == (0.01235, 2.988) and not drawn  # only told, nothing changed
    colours.fixed.setCurrentIndex(1)  # keep what is on screen
    assert colours.range() == (0.01235, 2.988) and drawn == [colours.range()]
    colours.show_fitted((0.0, 9.0))  # another time: the range stays
    assert colours.range() == (0.01235, 2.988) and colours.high.value() == 2.988
    panel.select_field("p")
    assert colours.range() is None and colours.fixed.currentData() is False and colours.unit.text() == "Pa"
    colours.high.setText("2 kPa")
    colours.high._commit()  # typing a number fixes the range
    assert colours.range()[1] == 2000.0 and colours.fixed.currentData() is True
    colours.low.setText("5000")
    colours.low._commit()
    assert colours.range() == (2000.0, 5000.0)  # the lowest first, whatever is typed first
    panel.select_field("U")
    assert colours.range() == (0.01235, 2.988)
    colours.map.setCurrentIndex(colours.map.findData("cividis"))

    window.close_project()
    window.open_project(tmp_path / "case")
    window.results_panel.set_available([0.0], ["U", "p"])
    assert colours.range() == (0.01235, 2.988) and remembered.load_colour_map() == "cividis"
    colours.fixed.setCurrentIndex(0)
    assert colours.range() is None and set(remembered.load_ranges(tmp_path / "case")) == {"p"}


def test_every_colour_map_on_offer_exists_and_its_picture_runs_from_end_to_end(qapp):
    from easyfoam.gui.colourscale import MAPS, swatch

    for name in MAPS:
        image = swatch(name).pixmap(54, 12).toImage()
        assert image.pixelColor(1, 6) != image.pixelColor(image.width() - 2, 6), name


@pytest.fixture()
def flow():
    """A small free-surface result: water up to 0.5, speed and pressure rising along x, two walls and an inlet."""
    pv = pytest.importorskip("pyvista")
    from easyfoam.results import CaseData

    grid = pv.ImageData(dimensions=(11, 5, 11), spacing=(0.1, 0.1, 0.1)).cast_to_unstructured_grid()
    centres = grid.cell_centers().points
    grid.cell_data["U"] = np.column_stack([centres[:, 0], 0 * centres[:, 0], 0 * centres[:, 0]])
    grid.cell_data["p"] = 10 * centres[:, 0]
    grid.cell_data["alpha.water"] = (centres[:, 2] < 0.5).astype(float)

    def wall(z, values):
        plane = pv.Plane(center=(0.5, 0.2, z), i_size=1, j_size=0.4, i_resolution=4, j_resolution=1)
        plane.cell_data["p"] = np.linspace(*values, 4)
        return plane

    patches = {"bed": wall(0.0, (0.0, 5.0)), "step": wall(0.3, (20.0, 40.0)), "inlet": wall(0.1, (0.0, 999.0))}
    return CaseData(grid, patches), {"bed": "wall", "step": "wall", "inlet": "patch"}


@pytest.fixture()
def viewer(qapp):
    pytest.importorskip("pyvistaqt")
    from easyfoam.gui.viewer import Viewer

    v = Viewer()
    v.show()
    qapp.processEvents()
    yield v
    v.close_view()
    v.close()


def scales(v):
    return [tuple(a.mapper.scalar_range) for a in v.plotter.renderer.actors.values()
            if getattr(a, "mapper", None) is not None and a.mapper.scalar_visibility]  # fmt: skip


def test_all_surfaces_share_one_scale_in_the_unit_of_the_list(viewer, flow):
    data, types = flow
    pipe = EXAMPLES["pipe"]("pipe")
    pipe.physics.rho = 1000.0
    viewer.show_results(data, types, quantity("p", pipe), "surface")
    assert viewer.shown_range == (0.0, 40000.0)  # both walls, in pascals, without the open inlet
    assert scales(viewer) == [(0.0, 40000.0)] * 2
    assert data.patches["bed"].cell_data["p"].max() == 5.0  # what was read is left alone
    viewer.show_results(data, types, quantity("p", pipe), "surface", limits=(1000.0, 3000.0), colour_map="cividis")
    assert scales(viewer) == [(1000.0, 3000.0)] * 2 and viewer.shown_range == (0.0, 40000.0)
    assert len(viewer.plotter.scalar_bars) == 1  # one scale for all surfaces; the heading of the view says of what


def test_the_numbers_of_the_scale_are_written_as_people_write_them():
    from easyfoam.gui.viewer import number_format

    def written(low, high):
        return [number_format(low, high) % (low + i * (high - low) / 4) for i in range(5)]

    assert written(0.0, 7868.0) == ["0", "1967", "3934", "5901", "7868"]
    assert written(-1755.0, 6393.0)[0] == "-1755" and written(0.0, 0.9232)[-1] == "0.923"
    assert len(set(written(7.0, 7.05))) == 5  # close together: more figures
    assert "e" in written(0.0, 3e9)[-1]


def test_slices_water_and_quantities_that_are_not_there(viewer, flow):
    data, types = flow
    project = weir("weir")
    speed = quantity("U", project)
    viewer.show_results(data, types, speed, "slice", when="at 2 s")
    assert viewer.shown_range == pytest.approx((0.05, 0.95)) == viewer.range_of(data, types, speed, "slice", "y", 0.5)
    viewer.show_results(data, types, speed, "slice", "x", 0.5)
    low, high = scales(viewer)[0]  # one speed everywhere: the scale still has two ends
    assert low < high and low == pytest.approx(high, rel=0.01)
    viewer.show_results(data, types, speed, "water")
    assert len(scales(viewer)) == 1 and viewer.shown_range[1] < 1.0
    viewer.show_results(data, types, quantity("alpha.water", project), "slice")
    assert scales(viewer) == [(0.0, 1.0)]  # by nature, whatever is on screen
    viewer.show_results(data, types, quantity("vorticity", project), "slice")
    assert viewer.shown_range is None and scales(viewer) == []


def test_a_scale_that_nearly_starts_at_nothing_starts_there(flow):
    from easyfoam.gui.viewer import value_range

    data, _types = flow
    data.internal.cell_data["s"] = np.linspace(2e-5, 12.0, data.internal.n_cells)
    data.internal.cell_data["t"] = np.linspace(3.0, 12.0, data.internal.n_cells)
    assert value_range([data.internal], "s") == (0.0, 12.0) and value_range([data.internal], "t") == (3.0, 12.0)
    assert value_range([], "s") is None


def test_the_colours_fit_the_whole_run(qapp, window, viewer, flow, monkeypatch):
    data, types = flow

    class Results:
        times = [0.0, 1.0, 2.0]

        def read(self, time):
            from easyfoam.results import CaseData

            grid = data.internal.copy()
            grid.cell_data["U"] = grid.cell_data["U"] * (1 + 3 * (time == 1.0))  # fastest in the middle of the run
            return CaseData(grid, data.patches)

    window.viewer = viewer
    monkeypatch.setattr(window, "_case_results", lambda: Results())
    monkeypatch.setattr(window, "refresh_view", lambda: None)
    try:
        window.results_panel.set_available(Results.times, ["U", "alpha.water"])
        window.results_panel.select_field("U", "slice")
        window.results_panel.colours.whole_run.click()
        assert window.results_panel.colours.range() == pytest.approx((0.05, 3.8))
        assert "3 saved times" in window.statusBar().currentMessage()
        window.results_panel.select_field("alpha.water", "slice")
        window.results_panel.colours.whole_run.click()
        assert window.results_panel.colours.range() == (0.0, 1.0)
    finally:
        window.viewer = None


def test_the_axes_keep_the_unit_their_label_states(window):
    """A short run used to show "Time [s] (x0.001)" and 0 to 900."""
    for plot in (window.plot, window.force_plot, window.probe_plot, window.flow_plot, window.motion_plot,
                 window.rotation_plot, window.upper_plot, window.lower_plot):  # fmt: skip
        for side in ("left", "bottom"):
            assert not plot.getAxis(side).autoSIPrefix
    window.motion_plot.plot([0.0, 0.4, 0.9], [0.0, 0.05, 0.1])
    window.motion_plot.getViewBox().updateAutoRange()
    assert "x0.001" not in window.motion_plot.getAxis("bottom").labelString()


def test_a_channel_leaves_the_geometry_step_as_wide_as_it_was(window, qapp):
    """A fourth button in the row pushed the settings out of sight sideways, with no scroll bar to say so."""
    from easyfoam.channel import Channel

    panel = window.geometry_panel
    before = panel.minimumSizeHint().width()
    window.apply_channel(Channel())
    qapp.processEvents()
    assert panel.remove_channel_button.isVisibleTo(panel)
    assert panel.minimumSizeHint().width() <= before
