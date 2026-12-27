"""v0.16 in the window: a pressure typed in pascals or as a head, animations, scenarios compared, the mesh study."""

import pytest

pytest.importorskip("PySide6")

from easyfoam.examples import pipe  # noqa: E402
from easyfoam.foam.boundaryfile import Patch  # noqa: E402
from easyfoam.model import Boundary  # noqa: E402

pytestmark = pytest.mark.gui

PATCHES = [Patch("inlet", "patch", 1, 0), Patch("outlet", "patch", 1, 1), Patch("pipe", "wall", 1, 2)]


def type_into(edit, text):
    edit.setText(text)
    edit.editingFinished.emit()


# --- pressure -------------------------------------------------------------------------------------------------------


def outlet_panel(project):
    from easyfoam.gui.panels import BoundaryPanel

    project.boundaries["outlet"] = Boundary(kind="pressureOutlet")
    panel = BoundaryPanel()
    panel.load(project, PATCHES)
    panel.patch_list.setCurrentRow(1)
    return panel


def test_the_pressure_of_an_outlet_is_typed_in_pascals_or_as_a_head(qapp):
    project = pipe("pipe")
    project.physics.rho = 1000.0
    panel = outlet_panel(project)
    assert panel.form.labelForField(panel.pressure).text() == "Pressure [Pa]"
    type_into(panel.pressure, "2 kPa")
    assert project.boundaries["outlet"].pressure == pytest.approx(2000.0)
    assert "0.2039 m of head" in panel.pressure_hint.text()
    type_into(panel.pressure, "1.5 m")  # a head of the fluid
    assert project.boundaries["outlet"].pressure == pytest.approx(1.5 * 1000.0 * 9.81)
    assert "1.5 m of head" in panel.pressure_hint.text()
    type_into(panel.pressure, "20 cm")
    assert project.boundaries["outlet"].pressure == pytest.approx(0.2 * 1000.0 * 9.81)


def test_what_is_neither_a_pressure_nor_a_head_is_refused(qapp):
    project = pipe("pipe")
    panel = outlet_panel(project)
    type_into(panel.pressure, "500")
    type_into(panel.pressure, "3 l/s")
    assert panel.pressure.problem and "discharge" in panel.pressure.problem
    assert project.boundaries["outlet"].pressure == 500.0


# --- animations -----------------------------------------------------------------------------------------------------


@pytest.fixture()
def state(tmp_path, monkeypatch):
    path = tmp_path / "state.json"
    monkeypatch.setenv("EASYFOAM_STATE_FILE", str(path))
    return path


@pytest.fixture()
def window(qapp, tmp_path, state):
    from easyfoam.examples import weir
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


@pytest.fixture()
def viewer(qapp):
    pytest.importorskip("pyvistaqt")
    from easyfoam.gui.viewer import Viewer

    v = Viewer()
    v.resize(480, 360)
    v.show()
    qapp.processEvents()
    yield v
    v.close_view()
    v.close()


def pictures_of(window, viewer, monkeypatch):
    """Stand in for the picture of the 3D view, which cannot be taken without a screen: a grey that follows the time."""
    import numpy as np

    taken = []

    def frame(scale=1):
        taken.append((window.results_panel.time.currentData(), scale))
        return np.full((120 * scale, 161 * scale, 3), 40 + 50 * len(taken), np.uint8)

    monkeypatch.setattr(viewer, "frame", frame)
    return taken


class Moving:
    """Results at four saved times: the water flows faster from one to the next."""

    times = [0.0, 1.0, 2.0, 3.0]

    def read(self, time):
        import numpy as np
        import pyvista as pv

        from easyfoam.results import CaseData

        grid = pv.ImageData(dimensions=(11, 5, 11), spacing=(0.1, 0.1, 0.1)).cast_to_unstructured_grid()
        centres = grid.cell_centers().points
        grid.cell_data["U"] = np.column_stack([centres[:, 0] * (1 + time), 0 * centres[:, 0], 0 * centres[:, 0]])
        grid.cell_data["alpha.water"] = (centres[:, 2] < 0.5).astype(float)
        return CaseData(grid, {})


def test_the_saved_times_are_played_one_after_the_other(qapp, window):
    panel = window.results_panel
    panel.set_available([0.0, 1.0], [])
    assert not panel.play_button.isEnabled() and not panel.animation_button.isEnabled()  # nothing to show
    panel.set_available([2.0], ["U"])
    assert not panel.play_button.isEnabled()  # one saved time does not move
    panel.set_available(Moving.times, ["U"])
    assert panel.play_button.isEnabled() and panel.animation_button.isEnabled()
    shown = []
    panel.view_changed.connect(lambda: shown.append(panel.time.currentData()))
    panel.play_button.click()  # at the last time: from the start again
    assert panel.play_button.text().strip() == "Stop" and shown == [0.0]
    for _ in range(3):
        panel._play_next()
    assert shown == [0.0, 1.0, 2.0, 3.0] and not panel.play_button.isChecked()
    assert panel.play_button.text().strip() == "Play"
    panel.time.setCurrentIndex(1)
    panel.play_button.click()
    panel._play_next()
    panel.play_button.click()  # stopped by hand: it stays where it is
    panel._play_next()
    assert panel.time.currentData() == 2.0 and not panel._player.isActive()


def test_the_dialog_of_an_animation_says_how_long_it_plays(qapp, tmp_path):
    from easyfoam.gui.animation import AnimationDialog

    times = [0.1 * i for i in range(11)]
    dialog = AnimationDialog(times, tmp_path / "weir-speed")
    assert dialog.video and dialog.path.text().endswith("weir-speed.mp4")
    assert "11 pictures: plays for 1.1 s" in dialog.note.text()
    dialog.kind.setCurrentIndex(dialog.kind.findData(".gif"))
    assert dialog.path.text().endswith("weir-speed.gif")
    dialog.first.setCurrentIndex(2)
    dialog.last.setCurrentIndex(8)
    dialog.every.setValue(4)
    dialog.fps.setValue(2)
    assert dialog.times() == pytest.approx([0.2, 0.6, 0.8]) and "3 pictures: plays for 1.5 s" in dialog.note.text()
    chosen = dialog.settings()
    assert chosen.path == tmp_path / "weir-speed.gif" and chosen.fps == 2 and chosen.scale == 1 and chosen.fix_colours
    dialog.last.setCurrentIndex(2)  # one time only
    assert not dialog.save.isEnabled() and "at least two" in dialog.note.text()
    fixed = AnimationDialog(times, tmp_path / "a", colours_fixed=True)
    assert not fixed.fix_colours.isEnabled() and not fixed.settings().fix_colours


def test_without_the_video_encoder_a_gif_is_offered(qapp, tmp_path, monkeypatch):
    from easyfoam import movie
    from easyfoam.gui.animation import AnimationDialog

    monkeypatch.setattr(movie, "mp4_ready", lambda: False)
    dialog = AnimationDialog([0.0, 1.0], tmp_path / "run")
    assert dialog.kind.currentData() == ".gif" and dialog.path.text().endswith("run.gif")
    assert not dialog.kind.model().item(0).isEnabled()
    with pytest.raises(ValueError, match="imageio-ffmpeg"):
        movie.Movie(tmp_path / "run.mp4")


@pytest.mark.parametrize("ending", [".gif", ".mp4"])
def test_the_3d_view_is_saved_at_every_saved_time(qapp, window, viewer, tmp_path, monkeypatch, ending):
    from easyfoam.gui.animation import AnimationSettings

    window.viewer = viewer
    monkeypatch.setattr(window, "_case_results", lambda: Moving())
    taken = pictures_of(window, viewer, monkeypatch)
    drawn = []
    draw = window.refresh_view
    monkeypatch.setattr(window, "refresh_view", lambda: (drawn.append(window.results_panel.time.currentData()), draw()))
    try:
        panel = window.results_panel
        panel.set_available(Moving.times, ["U", "alpha.water"])
        panel.select_field("U", "slice")
        panel.time.setCurrentIndex(1)
        drawn.clear()
        path = tmp_path / f"flow{ending}"
        saved = window.save_animation(AnimationSettings(path, [0.0, 1.0, 2.0, 3.0], fps=4), open_after=False)
        assert saved == path and path.stat().st_size > 1000
        assert drawn[-5:] == [0.0, 1.0, 2.0, 3.0, 1.0]  # every time, then back to the one that was shown
        assert taken == [(0.0, 1), (1.0, 1), (2.0, 1), (3.0, 1)]
        assert panel.time.currentData() == 1.0
        assert panel.colours.range() == pytest.approx((0.05, 3.8))  # one scale for the whole run: 0.95 x 4 at the end
        assert "4 pictures, 1 s" in window.statusBar().currentMessage()
        if ending == ".gif":
            from PIL import Image

            with Image.open(path) as gif:
                assert gif.n_frames == 4 and gif.size == (160, 120)
        else:
            import imageio_ffmpeg

            assert imageio_ffmpeg.count_frames_and_secs(str(path))[0] == 4
    finally:
        window.viewer = None


def test_an_animation_that_cannot_be_written_says_why(qapp, window, viewer, tmp_path, monkeypatch):
    from easyfoam.gui.animation import AnimationSettings

    said = []
    window.notify = lambda *args, **kw: said.append(args)
    window.results_panel.set_available([1.0], ["U"])
    assert window.save_animation(AnimationSettings(tmp_path / "a.gif", [1.0])) is None and "two saved times" in said[-1][1]
    window.viewer = viewer
    monkeypatch.setattr(window, "_case_results", lambda: Moving())
    pictures_of(window, viewer, monkeypatch)
    try:
        window.results_panel.set_available(Moving.times, ["U"])
        window.results_panel.select_field("U", "slice")
        missing = tmp_path / "no-such-folder" / "a.gif"
        assert window.save_animation(AnimationSettings(missing, [0.0, 1.0]), open_after=False) is None
        assert "could not be saved" in said[-1][1] and not missing.exists()
    finally:
        window.viewer = None


# --- scenarios ------------------------------------------------------------------------------------------------------


def test_the_dialog_for_a_new_scenario_checks_the_name(qapp):
    from easyfoam.gui.scenarios import NewScenarioDialog

    dialog = NewScenarioDialog(["base", "high"], has_mesh=False)
    assert not dialog.ok.isEnabled() and not dialog.with_mesh.isEnabled() and "Give the scenario a name" in dialog.note.text()
    dialog.name.setText("High")
    assert not dialog.ok.isEnabled() and "already" in dialog.note.text()
    dialog.name.setText("base")
    assert not dialog.ok.isEnabled() and "the project itself" in dialog.note.text()
    dialog.name.setText("gate 0.15 m")
    assert dialog.ok.isEnabled() and dialog.folder() == "gate_0.15_m" and "“gate_0.15_m”" in dialog.note.text()
    dialog.name.setText("with-baffles")
    assert dialog.ok.isEnabled() and dialog.note.text() == ""
    assert NewScenarioDialog([], has_mesh=True).with_mesh.isChecked()


def test_a_scenario_is_made_from_the_window_and_carried_on_in(qapp, window, tmp_path):
    from easyfoam.model import Project

    case = tmp_path / "case"
    window.project.boundaries["inlet"].flow_rate = 0.06  # a change not saved yet: it goes along
    path = window.new_scenario("High flow")
    assert path == case / "scenarios" / "High_flow" and window.case_dir == path
    assert window.project.boundaries["inlet"].flow_rate == 0.06 and window.project.name == "weir_High_flow"
    assert "case › scenario High_flow" in window.windowTitle()
    assert Project.load(case).boundaries["inlet"].flow_rate == 0.06  # the base was saved before it was left
    window._fill_scenario_menu()
    entries = [a for a in window.scenario_menu.actions() if a.isCheckable()]
    assert [a.text() for a in entries] == ["The project itself (case)    — not meshed yet", "High_flow    — not meshed yet"]
    assert [a.isChecked() for a in entries] == [False, True]
    assert window.open_scenario(case) and window.case_dir == case and "scenario" not in window.windowTitle()
    said = []
    window.notify = lambda title, text, level="info": said.append((text, level))
    assert window.new_scenario("High flow") is None and "already" in said[-1][0] and said[-1][1] == "error"
    assert window.case_dir == case
    assert window.new_scenario("low", open_after=False) == case / "scenarios" / "low" and window.case_dir == case
    from easyfoam.gui.search import collect

    found = {entry.text for entry in collect(window)}
    assert {"New scenario…", "Compare scenarios…"} <= found  # both are found by the search box
    assert window.compare_action.isEnabled() and window.new_scenario_action.isEnabled()
    window.close_project()
    assert not window.compare_action.isEnabled() and not window.new_scenario_action.isEnabled()


def _case(name, folder, flow, level, long=None):
    from easyfoam import scenarios as sc
    from easyfoam.examples import weir

    project = weir(name)
    project.boundaries["inlet"].flow_rate = flow
    numbers = [sc.KeyNumber("discharge:outlet", "Discharge through outlet", "m³/s", flow),
               sc.KeyNumber("level:1", "Water level at gauge 1", "m", level)]  # fmt: skip
    return sc.Case(name, folder / name, project, numbers, long)


def test_the_comparison_shows_numbers_settings_and_long_sections(qapp, tmp_path):
    import numpy as np
    from PySide6.QtCore import Qt

    pytest.importorskip("pyqtgraph")
    from easyfoam.gui.scenarios import CompareDialog
    from tests.test_v16_core import _along

    x = np.linspace(0, 10, 51)
    cases = [_case("base", tmp_path, 0.05, 0.63, _along(x, 0.6 + 0 * x, 0.65 + 0 * x, 0.05)),
             _case("high", tmp_path, 0.08, 0.675, _along(x, 0.65 + 0 * x, 0.7 + 0 * x, 0.08)),
             _case("idle", tmp_path, 0.05, 0.63)]  # fmt: skip
    cases[2].numbers, cases[2].note = [], "not run yet"
    dialog = CompareDialog(cases)
    assert [dialog.chosen.item(i).text() for i in range(3)] == ["base", "high", "idle   (not run yet)"]
    assert [c.name for c in dialog.cases()] == ["base", "high"]  # what has not run is not ticked
    table = dialog.table
    assert [table.horizontalHeaderItem(i).text() for i in range(table.columnCount())] == [
        "Quantity", "Unit", "base", "high", "Change"]  # fmt: skip
    assert [table.item(0, c).text() for c in range(5)] == ["Discharge through outlet", "m³/s", "0.05", "0.08", "+60.0 %"]
    assert table.item(0, 4).font().bold() and [table.item(1, c).text() for c in (2, 3, 4)] == ["0.63", "0.675", "+7.1 %"]
    assert dialog.setup.rowCount() == 1 and "1 setting(s) differ from base" in dialog.setup_note.text()
    assert [dialog.setup.item(0, c).text() for c in range(3)] == ["boundaries › inlet › flow rate", "0.05", "0.08"]
    lines = lambda: [item.name() for item in dialog.plot.getPlotItem().listDataItems()]  # noqa: E731
    assert dialog.drawn() == ["base", "high"] and lines() == ["bed", "base", "high"]
    dialog.along.setCurrentIndex(3)  # the Froude number: no bed under it
    assert lines() == ["base", "high"] and dialog.along_title() == "Froude number along the channel"
    dialog.along.setCurrentIndex(0)
    picture = dialog.figure()
    assert picture[:8] == b"\x89PNG\r\n\x1a\n" and len(picture) > 5000
    dialog.reference.setCurrentIndex(1)  # the changes are from "high" now
    assert [c.name for c in dialog.cases()] == ["high", "base"]
    assert [table.item(0, c).text() for c in (2, 3, 4)] == ["0.08", "0.05", "-37.5 %"]
    written = dialog.save_table(tmp_path / "compared.csv").read_text(encoding="utf-8-sig").splitlines()
    assert written[0] == "quantity,unit,high,base" and written[1].startswith("Discharge through outlet,m³/s,0.08,0.05")
    dialog.chosen.item(2).setCheckState(Qt.CheckState.Checked)  # also what has not run: its columns stay empty
    assert [c.name for c in dialog.cases()] == ["high", "base", "idle"] and "idle: not run yet." in dialog.note.text()
    assert [table.item(0, c).text() for c in (5, 6)] == ["—", "—"]
    for row in (0, 2):
        dialog.chosen.item(row).setCheckState(Qt.CheckState.Unchecked)
    assert not dialog.csv_button.isEnabled() and not dialog.report_button.isEnabled()
    assert "Tick two scenarios or more" in dialog.note.text() and dialog.save_table(tmp_path / "none.csv") is None
    same = CompareDialog([_case("base", tmp_path, 0.05, 0.63), _case("finer", tmp_path, 0.05, 0.64)])
    assert same.setup.rowCount() == 0 and "The set-ups are the same" in same.setup_note.text()
    assert same.drawn() == [] and same.figure() is None and "needs free-surface results" in same.along_note.text()


def test_the_window_compares_its_scenarios_and_writes_the_comparison(qapp, window, tmp_path):
    from easyfoam import scenarios as sc
    from tests.test_v16_core import _weir_run

    case = tmp_path / "case"
    said = []
    window.notify = lambda title, text, level="info": said.append(text)
    assert window.compare_scenarios(show=False) is None and "no scenarios" in said[-1]
    _weir_run(case, 0.05, 0.63, project=window.project)
    high = sc.create(case, "high", sc.set_value(window.project, "boundaries.inlet.flow_rate", "0.08"))
    _weir_run(high, 0.08, 0.675, project=sc.Project.load(high))
    idle = sc.create(case, "idle")
    dialog = window.compare_scenarios(show=False)
    assert [dialog.chosen.item(i).text() for i in range(3)] == ["base", "high", "idle   (not run yet)"]
    assert [c.name for c in dialog.cases()] == ["base", "high"]
    rows = {dialog.table.item(r, 0).text(): r for r in range(dialog.table.rowCount())}
    row = rows["Discharge through outlet"]
    assert [dialog.table.item(row, c).text() for c in (2, 3, 4)] == ["0.05", "0.08", "+60.0 %"]
    out = window.write_comparison(dialog, tmp_path / "compared.html", open_after=False)
    page = out.read_text(encoding="utf-8")
    assert "case: scenarios compared" in page and "+60.0 %" in page and "boundaries › inlet › flow rate" in page
    _weir_run(idle, 0.05, 0.64, project=sc.Project.load(idle))  # it has run in the meantime
    dialog.read_again()
    assert [c.name for c in dialog.cases()] == ["base", "high", "idle"]
    assert dialog.table.columnCount() == 7 and dialog.table.item(row, 5).text() == "0.05"
    window.results_panel.compare_requested.emit()
    assert window._compare_dialog is not dialog and window._compare_dialog.isVisible()
    window._compare_dialog.close()
    dialog.close()



def test_levels_are_compared_in_metres_and_the_size_of_the_mesh_is_not_set_in_bold(qapp):
    from pathlib import Path

    from easyfoam import report as rp
    from easyfoam import scenarios as sc
    from easyfoam.examples import weir
    from easyfoam.gui.scenarios import CompareDialog

    def case(name, cells, level):  # a river 0.67 m deep, 99 m above the datum
        numbers = [sc.KeyNumber("cells", "Cells in the mesh", "", cells), sc.KeyNumber("reached", "Run to", "s", 20.0),
                   sc.KeyNumber("level:1", "Water level at gauge 1", "m", level, 0.67)]  # fmt: skip
        return sc.Case(name, Path(name), weir(name), numbers)

    cases = [case("base", 20192, 99.67), case("fine", 68000, 99.69)]
    table = CompareDialog(cases, plots=False).table
    assert table.item(0, 4).text() == "+236.8 %" and not table.item(0, 4).font().bold()  # said, but it is no result
    assert table.item(2, 4).text() == "+0.02 m" and table.item(2, 4).font().bold()  # 3 % of the depth there
    page = rp.render_html(sc.comparison_report(cases))
    assert "+0.02 m" in page and "in percent it would depend on where the datum is" in page


# --- mesh sensitivity -----------------------------------------------------------------------------------------------


def test_the_dialog_of_a_mesh_study_says_what_will_be_run(qapp, tmp_path):
    from easyfoam import meshstudy as ms
    from easyfoam.examples import weir
    from easyfoam.gui.meshstudy import MeshStudyDialog
    from tests.test_v16_core import _study

    project = weir("weir")
    dialog = MeshStudyDialog(project, seconds=600.0)
    assert dialog.kind.currentData() == "coarser" and dialog.ratio.value() == 1.5 and dialog.run_button.isEnabled()
    lines = dialog.preview.text().splitlines()
    assert lines[0] == "coarsest: 43 × 4 × 11 cells in the base mesh; its run takes less than a minute"
    assert lines[1] == "coarse: 64 × 5 × 16 cells in the base mesh; its run takes about 2 min"
    assert lines[2] == "this mesh: 96 × 8 × 24 cells in the base mesh (the project itself)"
    assert lines[3] == "Together about 2 min of running, and the time to make the meshes."
    asked = []
    dialog.run_requested.connect(lambda kind, ratio: asked.append((kind, ratio)))
    dialog.kind.setCurrentIndex(dialog.kind.findData("finer"))
    dialog.ratio.setValue(2.0)
    assert "finest: 384 × 32 × 96 cells in the base mesh; its run takes about 42 h 40 min" in dialog.preview.text()
    dialog.run_button.click()
    assert asked == [("finer", 2.0)]
    dialog.set_running(True, "Mesh 1 of 2 (fine): meshing…")
    assert not dialog.run_button.isEnabled() and not dialog.stop_button.isHidden() and not dialog.kind.isEnabled()
    dialog.set_running(False, "Mesh study finished in 3 min.")
    assert dialog.run_button.isEnabled() and dialog.stop_button.isHidden() and "finished" in dialog.progress.text()
    assert dialog.table.rowCount() == 0 and "No study has been made" in dialog.notes.text()
    unknown = MeshStudyDialog(project)  # the computer time of the project's run is not known
    assert "coarse: 64 × 5 × 16 cells in the base mesh; its run takes about 0.18 times this mesh's" in unknown.preview.text()
    assert "Together about 0.23 times the run of this mesh, and the time to make the meshes." in unknown.preview.text()
    idle = MeshStudyDialog(project, has_results=False)
    assert not idle.run_button.isEnabled() and "Run the project itself first" in idle.preview.text()
    project.mesh.base.cells = [3, 2, 2]
    small = MeshStudyDialog(project)
    assert not small.run_button.isEnabled() and "fewer than two cells" in small.preview.text()
    # a study made before is shown at once
    project, study = _study()
    shown = MeshStudyDialog(project, study=study)
    table = shown.table
    assert [table.horizontalHeaderItem(c).text() for c in (0, 2, 4, 5, 9)] == [
        "Quantity", "coarsest\n(2,240 cells)", "this mesh\n(11,340 cells)", "Change", "Verdict"]  # fmt: skip
    assert table.horizontalHeaderItem(7).text() == "On a mesh\nwithout end"
    rows = {table.item(r, 0).text(): r for r in range(table.rowCount())}
    level = rows["Water level at gauge 1"]
    assert [table.item(level, c).text() for c in (4, 5, 6, 8, 9)] == ["0.6716", "+0.5 %", "1.97", "0.5 %", "mesh-independent"]
    froude = table.item(rows["Largest Froude number"], 9)
    assert froude.text() == "depends on the mesh" and "up and down" in froude.toolTip() and froude.font().bold()
    assert shown.summary.text() == ('<b style="color: #b91c1c;">Some results depend on the mesh.</b> 2 of 3 key numbers are '
                                    "mesh-independent (within 2%). These depend on it: largest Froude number (16.3%). A finer "
                                    "mesh is needed before those are used.")  # fmt: skip
    assert "Made 2026-12-27 10:00." in shown.notes.text() and "Click a row" in shown.notes.text()
    assert shown.row_note.text() == ""
    table.setCurrentCell(rows["Largest Froude number"], 0)  # what is said about a number, under the table
    assert shown.row_note.text().startswith("<b>Largest Froude number:</b> goes up and down from mesh to mesh")
    table.setCurrentCell(level, 3)
    assert "the changes shrink as the mesh gets finer" in shown.row_note.text()
    table.setCurrentCell(rows["Cells in the mesh"], 0)
    assert "not judged" in shown.row_note.text()
    assert shown.csv_button.isEnabled() and shown.save_table(tmp_path / "study.csv").is_file()
    project.run.end_time = 30.0
    stale = MeshStudyDialog(project, study=study, changed=ms.changed_since(study, project))
    assert "The set-up has changed since this study was made</b> (run › end time)" in stale.summary.text()


class _Signal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def emit(self, *args):
        for slot in self.slots:
            slot(*args)


def _threads(monkeypatch):
    """Jobs that do not run: the test ends each one as OpenFOAM would. Returns the list of the ones started."""
    from collections import deque
    from types import SimpleNamespace

    import easyfoam.gui.main_window as mw
    from easyfoam.foam.logparser import LogParser

    started = []

    class Thread:
        def __init__(self, case_dir, runtime, name, steps, parse_step=None, parent=None):
            self.name, self.lines, self.stage = name, deque(), "run" if parse_step else "mesh"
            self.job = SimpleNamespace(case_dir=case_dir, parser=LogParser())
            self.step_started, self.finished_with, self.stopped = _Signal(), _Signal(), False

        def start(self):
            started.append(self)

        def wait(self, _milliseconds):
            return True

        def stop(self):
            self.stopped = True

    monkeypatch.setattr(mw, "JobThread", Thread)
    monkeypatch.setattr(mw, "prepare_mesh", lambda case, project: [])
    monkeypatch.setattr(mw, "prepare_run", lambda case, project, resume=False: [])
    return started


def test_the_window_runs_a_mesh_study_mesh_after_mesh(qapp, window, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from easyfoam import meshstudy as ms
    from easyfoam.foam.logparser import LogParser
    from easyfoam.pipeline import JobResult
    from tests.test_v14_report import LOG
    from tests.test_v16_core import _Ran, _weir_run

    case = tmp_path / "case"
    started = _threads(monkeypatch)
    window.runtime = SimpleNamespace(label="v2506")
    said = []
    window.notify = lambda title, text, level="info": said.append(text)
    dialog = window.mesh_study(show=False)
    assert not dialog.run_button.isEnabled() and "Run the project itself first" in dialog.preview.text()
    assert window.run_mesh_study() is False and "Run the project itself first" in said[-1] and not started
    _weir_run(case, 0.05, 0.634, 96 * 8 * 24, window.project)
    (case / "log.interFoam").write_text(LOG)
    window._mesh_cells = 18432
    dialog = window.mesh_study(show=False)
    assert dialog.run_button.isEnabled() and "Together less than a minute of running" in dialog.preview.text()
    own = []
    monkeypatch.setattr(window, "_load_residual_history", lambda: own.append("the project's residuals"))
    dialog.run_button.click()
    folder = case / ".easyfoam" / "mesh-study"
    assert len(started) == 1 and started[0].name == "mesh study" and started[0].job.case_dir == folder / "coarsest"
    assert "mesh 1 of 2 (coarsest): meshing" in dialog.progress.text() and not dialog.stop_button.isHidden()
    assert not window.mesh_action.isEnabled() and window.stop_action.isEnabled()
    assert "mesh 1 of 2 (coarsest): meshing" in window.run_panel.status.text()
    for name, stage in (("coarsest", "mesh"), ("coarsest", "run"), ("coarse", "mesh"), ("coarse", "run")):
        thread = started[-1]
        assert (thread.job.case_dir.name, thread.stage) == (name, stage)
        thread.lines.append("    cells:            123")  # checkMesh of a mesh of the study
        thread.finished_with.emit(_Ran(thread.job.case_dir, None, stage, []).run())
    assert len(started) == 4 and window.thread is None and window._study is None
    assert window._mesh_cells == 18432  # the cells of the project's own mesh are not taken from the study's
    assert len(own) == 1  # and the residuals plotted are the project's again, not those of the last mesh
    assert window.mesh_action.isEnabled() and dialog.run_button.isEnabled() and dialog.stop_button.isHidden()
    assert dialog.progress.text().startswith("Mesh study finished in")
    assert dialog.study is not None and [lv.name for lv in dialog.study.levels] == ["coarsest", "coarse", "this mesh"]
    rows = {dialog.table.item(r, 0).text(): r for r in range(dialog.table.rowCount())}
    assert dialog.table.item(rows["Water level at gauge 1"], 9).text() == "mesh-independent"
    assert dialog.summary.text().startswith('<b style="color: #15803d;">The results do not depend on the mesh.</b> ')
    assert ms.load(case).table() == dialog.study.table()
    # again: nothing is run, the meshes are read again
    assert window.run_mesh_study() is True and len(started) == 4 and "run before" in dialog.progress.text()
    # the report of the project carries the study
    out = window.write_report(tmp_path / "report.html", open_after=False)
    assert "Mesh sensitivity (3 meshes" in out.read_text(encoding="utf-8")
    # stopped: what was found before stays
    assert window.run_mesh_study("one", 2.0) is True and len(started) == 5
    window.stop_job()
    assert started[-1].stopped
    started[-1].finished_with.emit(JobResult(False, 1, None, True, LogParser()))
    assert window.thread is None and window._study is None and "Mesh study stopped after" in dialog.progress.text()
    assert [lv.name for lv in dialog.study.levels] == ["coarsest", "coarse", "this mesh"]
    # a mesh that fails ends the study, and the window says why
    assert window.run_mesh_study("one", 2.0) is True and len(started) == 6
    started[-1].finished_with.emit(JobResult(False, 1, "snappyHexMesh", False, LogParser(), ["FOAM FATAL ERROR"]))
    assert window._study is None and "failed in step 'snappyHexMesh'" in dialog.progress.text()
    assert window.failure is not None and window.failure.fixes == [] and len(started) == 6
    if window.failure_dialog is not None:
        window.failure_dialog.close()
    dialog.close()
    from easyfoam.gui.search import collect

    entries = collect(window)
    assert "Mesh sensitivity…" in {entry.text for entry in entries}
    from easyfoam.gui.search import find

    for words, command in (("grid independence", "Mesh sensitivity…"), ("gci", "Mesh sensitivity…"),
                           ("variant", "New scenario…"), ("versus", "Compare scenarios…")):  # fmt: skip
        assert command in [entry.text for entry in find(entries, words)][:3], words
