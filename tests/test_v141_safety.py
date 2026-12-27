"""v0.14.1: no way to lose work: saves that are whole or not at all, earlier versions, damaged and newer projects, a
save that fails, and a project open twice."""

import datetime as dt
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from easyfoam import storage
from easyfoam.cli import main as cli
from easyfoam.examples import weir
from easyfoam.model import FORMAT_VERSION, PROJECT_FILE, NewerProjectError, Project, ProjectFileError, newer_settings


@pytest.fixture()
def case(tmp_path):
    weir("weir").save(tmp_path / "case")
    return tmp_path / "case"


def end_time(case) -> float:
    return json.loads((case / PROJECT_FILE).read_text(encoding="utf-8"))["run"]["end_time"]


def save_with(case, end: float) -> None:
    project = Project.load(case)
    project.run.end_time = end
    project.save(case)


def make_newer(case) -> str:
    path = case / PROJECT_FILE
    data = json.loads(path.read_text(encoding="utf-8"))
    data["saved_by"] = "99.0.0"
    data["heat"] = {"on": True}
    data["shapes"][0]["thermal"] = 1
    path.write_text(json.dumps(data), encoding="utf-8")
    return path.read_text(encoding="utf-8")


# --- saving -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("step", ["write", "swap"])
def test_a_save_that_fails_halfway_leaves_the_project_as_it_was(case, monkeypatch, step):
    before = (case / PROJECT_FILE).read_bytes()
    project = Project.load(case)
    project.run.end_time = 99

    def fail(*_args, **_kw):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "fsync" if step == "write" else "replace", fail)
    with pytest.raises(OSError, match="No space"):
        project.save(case)
    monkeypatch.undo()
    assert (case / PROJECT_FILE).read_bytes() == before
    assert not list(case.glob("*.tmp"))  # nothing left lying about


def test_a_file_held_for_a_moment_by_another_program_is_waited_for(case, monkeypatch):
    swap, tries = os.replace, []

    def busy(a, b):
        tries.append(a)
        if len(tries) < 3:
            raise PermissionError(13, "in use")
        swap(a, b)

    monkeypatch.setattr(os, "replace", busy)
    save_with(case, 42)
    assert end_time(case) == 42 and len(tries) == 3


def test_a_write_protected_project_is_not_overwritten(case):
    path = case / PROJECT_FILE
    os.chmod(path, 0o444)
    try:
        with pytest.raises(PermissionError):
            save_with(case, 5)
        assert end_time(case) == 20
    finally:
        os.chmod(path, 0o666)


def test_each_change_keeps_the_version_before_it(case):
    assert storage.versions(case) == []
    Project.load(case).save(case)  # nothing changed: nothing written, nothing kept
    assert storage.versions(case) == []
    for end in (1, 2, 3):
        save_with(case, end)
    assert [v.data()["run"]["end_time"] for v in storage.versions(case)] == [2, 1, 20]
    storage.restore(case, storage.versions(case)[1])
    assert end_time(case) == 1
    assert storage.versions(case)[0].data()["run"]["end_time"] == 3  # the one gone back from is kept too


def test_versions_thin_out_with_age_but_reach_back():
    start, kept = dt.datetime(2026, 1, 1, 8), []
    for minute in range(150):  # a change every minute
        kept.insert(0, storage.Version(Path(str(minute)), start + dt.timedelta(minutes=minute)))
        spare = storage._surplus(kept)
        kept = [v for v in kept if v not in spare]
    ages = [int((kept[0].when - v.when).total_seconds() / 60) for v in kept]
    assert ages[:5] == [0, 1, 2, 3, 4] and ages[-1] == 149  # the last five, and back to the very first
    assert all(9 <= b - a <= 11 for a, b in zip(ages[6:], ages[7:])) and len(kept) < storage.MOST_KEPT


# --- files that cannot be read, or not all of it -------------------------------------------------------------------


@pytest.mark.parametrize("content", [b"", b"\0" * 400, b'{"name": "weir", "sha', b"[1, 2]", b'{"shapes": 3}', b"\xff\xfe\x00"])
def test_a_damaged_project_is_recognised(case, content):
    (case / PROJECT_FILE).write_bytes(content)
    with pytest.raises(ProjectFileError):
        Project.load(case)


def test_a_newer_project_is_never_overwritten(case):
    before = make_newer(case)
    assert newer_settings(json.loads(before)) == ["shapes.thermal", "heat"]
    with pytest.raises(NewerProjectError, match="EasyFOAM 99.0.0 and has settings .*shapes.thermal, heat"):
        save_with(case, 5)
    assert (case / PROJECT_FILE).read_text(encoding="utf-8") == before


def test_what_is_not_newer_is_saved_as_usual(case):
    data = json.loads((case / PROJECT_FILE).read_text(encoding="utf-8"))
    assert newer_settings({**data, "saved_by": "99.0.0"}) == []  # a newer program, but nothing here is unknown
    assert newer_settings({**data, "dropped_long_ago": 1, "saved_by": "0.2.0"}) == []  # an old setting, no longer used
    data.pop("saved_by")
    assert newer_settings({**data, "dropped_long_ago": 1}) == []  # written before 0.14.1
    assert newer_settings({**data, "format_version": FORMAT_VERSION + 1}) == ["its file format"]


# --- one writer at a time ------------------------------------------------------------------------------------------




def test_a_project_is_open_for_changes_in_one_place_only(case):
    lock = storage.CaseLock(case)
    assert lock.take() and lock.take() and lock.held
    with pytest.raises(storage.InUse, match="since"):
        storage.CaseLock(case).take()
    lock.release()
    other = storage.CaseLock(case)
    assert other.take()
    other.release()


def test_a_crash_leaves_no_lock_behind(case):
    held = "lock = CaseLock(Path(sys.argv[1])); lock.take(); print('held', flush=True); sys.stdin.read()"
    code = "import sys; from pathlib import Path; from easyfoam.storage import CaseLock; " + held
    holder = subprocess.Popen([sys.executable, "-c", code, str(case)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "held"
        with pytest.raises(storage.InUse):
            storage.CaseLock(case).take()
    finally:
        holder.kill()  # as a crash would end it
        holder.wait(10)
        holder.stdin.close()
        holder.stdout.close()
    lock, until = storage.CaseLock(case), time.monotonic() + 10
    while not lock.held:  # the system ends the holder's own children a moment after it
        try:
            lock.take()
        except storage.InUse:
            assert time.monotonic() < until, "the lock outlived the program that held it"
            time.sleep(0.05)
    lock.release()


def test_where_no_lock_can_be_made_the_project_still_opens(case, monkeypatch):
    def refuse(*_args):
        raise OSError(95, "not supported")

    monkeypatch.setattr(storage, "lock_file", refuse)
    lock = storage.CaseLock(case)
    assert lock.take() is False and not lock.held


def test_commands_leave_a_project_alone_that_is_open_newer_or_damaged(case, capsys):
    change = ["structure", str(case), "ogee"]
    lock = storage.CaseLock(case)
    lock.take()
    before = (case / PROJECT_FILE).read_bytes()
    assert cli(change) == 2 and "open in another EasyFOAM" in capsys.readouterr().err
    assert cli(["info", str(case)]) == 0  # looking is fine
    lock.release()
    assert (case / PROJECT_FILE).read_bytes() == before
    assert cli(change) == 0 and (case / PROJECT_FILE).read_bytes() != before
    assert cli(change) == 0  # the first command let go of it
    newer = make_newer(case)
    capsys.readouterr()
    assert cli(change) == 2 and "does not know: shapes.thermal, heat" in capsys.readouterr().err
    assert (case / PROJECT_FILE).read_text(encoding="utf-8") == newer
    (case / PROJECT_FILE).write_bytes(b"{")
    assert cli(["info", str(case)]) == 2 and "last version kept" in capsys.readouterr().err


# --- in the window -------------------------------------------------------------------------------------------------


@pytest.fixture()
def windows(qapp, tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from easyfoam.gui.main_window import MainWindow

    monkeypatch.setenv("EASYFOAM_STATE_FILE", str(tmp_path / "state.json"))
    made = []

    def make(answer=None):
        w = MainWindow(enable_3d=False, detect=False)
        w.told, w.asked, w.answers = [], [], [answer] if answer is not None else []
        w.notify = lambda title, text, level="info": w.told.append(text)
        w.ask = lambda title, text, choices: (w.asked.append(text), w.answers.pop(0))[1]
        made.append(w)
        return w

    yield make
    for w in made:
        w.ask = lambda title, text, choices: len(choices) - 2  # go without the changes
        w.close()


def change(w, end: float) -> None:
    w.run_panel.end_time.setText(str(end))
    w.run_panel.end_time.editingFinished.emit()


@pytest.mark.gui
def test_a_damaged_project_goes_back_to_an_earlier_version(windows, case):
    save_with(case, 30)
    save_with(case, 40)
    (case / PROJECT_FILE).write_bytes(b"\0" * 900)
    w = windows()
    offered = []
    w.choose_version = lambda found, reason="": offered.append((found, reason)) or found[0]
    w._open_recent(str(case))
    assert w.project.run.end_time == 30 and end_time(case) == 30
    assert "is empty" in offered[0][1] and len(offered[0][0]) == 2
    assert [p.read_bytes() for p in (case / storage.VERSIONS).glob("damaged-*")] == [b"\0" * 900]


@pytest.mark.gui
def test_a_project_that_cannot_be_opened_leaves_the_one_open_alone(windows, case, tmp_path):
    weir("bad").save(tmp_path / "bad")
    (tmp_path / "bad" / PROJECT_FILE).write_text('{"name": "ba')
    w = windows()
    assert w.open_project(case)
    change(w, 55)  # still waiting to be saved ...
    assert not w.open_project(tmp_path / "bad")
    assert "cut short" in w.told[-1] and "No earlier version" in w.told[-1]
    assert w.case_dir == case and w.project.run.end_time == 55 and end_time(case) == 55  # ... and it was
    with pytest.raises(storage.InUse):  # still ours
        storage.CaseLock(case).take()
    lock = storage.CaseLock(tmp_path / "bad")
    assert lock.take()  # and that one is not kept from anyone
    lock.release()


@pytest.mark.gui
def test_a_newer_project_opens_to_look_only_and_a_copy_can_be_worked_on(windows, case, tmp_path):
    before = make_newer(case)
    w = windows()
    assert w.open_project(case)
    assert not w.banner.isHidden() and "99.0.0" in w.banner.text.text() and "look at only" in w.windowTitle()
    change(w, 7)
    assert not w.save_project() and (case / PROJECT_FILE).read_text(encoding="utf-8") == before
    w.runtime = object()
    assert not w._can_start() and "Save a copy" in w.told[-1]
    w.runtime = None
    assert w.save_copy(tmp_path / "copy")
    assert w.case_dir == tmp_path / "copy" and w.project.run.end_time == 7 and w.project.name == "copy"
    assert w.banner.isHidden() and w.save_project() and end_time(tmp_path / "copy") == 7


@pytest.mark.gui
def test_a_save_that_fails_says_so_until_it_works_and_nothing_is_lost(windows, case, monkeypatch):
    w = windows()
    w.open_project(case)
    works = Project.save

    def full(self, case_dir):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Project, "save", full)
    change(w, 61)
    assert not w.save_project()
    assert "Not saved: no space left on device" in w.banner.text.text() and "NOT SAVED" in w.windowTitle()
    assert w._retry_timer.isActive()
    w.runtime = object()
    assert not w._can_start()  # no run on a set-up that is not on disk
    w.runtime = None
    w.answers = [2]  # Cancel
    w.close_project()
    assert w.project is not None and w.project.run.end_time == 61 and "No space" in w.asked[-1]
    w.undo()  # changes still work
    w.redo()
    assert w.project.run.end_time == 61
    monkeypatch.setattr(Project, "save", works)
    w._retry_timer.timeout.emit()
    assert w.banner.isHidden() and not w._retry_timer.isActive() and end_time(case) == 61
    assert "NOT SAVED" not in w.windowTitle()


@pytest.mark.gui
def test_quitting_with_unsaved_changes_asks_first(windows, case, tmp_path, monkeypatch):
    w = windows()
    w.show()
    w.open_project(case)
    os.chmod(case / PROJECT_FILE, 0o444)
    try:
        change(w, 62)
        w.answers = [2]
        assert not w.close() and w.isVisible() and "write-protected" in w.asked[-1]
        monkeypatch.setattr("easyfoam.gui.main_window.QFileDialog.getSaveFileName",
                            lambda *a, **k: (str(tmp_path / "saved"), ""))  # fmt: skip
        w.answers = [0]  # Save a copy as…
        assert w.close()
        assert end_time(tmp_path / "saved") == 62 and end_time(case) == 20
    finally:
        os.chmod(case / PROJECT_FILE, 0o666)


@pytest.mark.gui
def test_the_same_project_in_two_windows_is_changed_in_one_only(windows, case):
    one, two = windows(), windows(1)
    one.open_project(case)
    assert not two.open_project(case) and two.project is None  # Cancel
    two.answers = [0]
    assert two.open_project(case) and "another EasyFOAM window" in two.banner.text.text()
    change(one, 111)
    one.save_project()
    change(two, 5)
    two.save_project()
    assert end_time(case) == 111
    one.close_project()
    two.answers = [1]  # open it again, without the changes made while looking
    assert two.open_project(case) and two.banner.isHidden() and two.project.run.end_time == 111
    change(two, 6)
    assert two.save_project() and end_time(case) == 6


@pytest.mark.gui
def test_going_back_to_an_earlier_version_can_be_undone(windows, case):
    w = windows()
    w.open_project(case)
    w.go_back_to_version()
    assert "No earlier versions yet" in w.told[-1]
    change(w, 71)
    w.save_project()
    change(w, 72)
    w.choose_version = lambda found, reason="": found[-1]
    w.go_back_to_version()
    assert w.project.run.end_time == 20 and end_time(case) == 20 and w.run_panel.end_time.text() == "20"
    w.undo()
    assert w.project.run.end_time == 72 and end_time(case) == 72


@pytest.mark.gui
def test_the_list_of_versions_says_what_each_holds(qapp, case):
    pytest.importorskip("PySide6")
    from easyfoam.gui.safety import VersionsDialog, usable_versions, when_in_words

    save_with(case, 33)
    storage.keep_version(case)
    (storage.versions(case)[0].path).write_text("{")  # one that cannot be read is not offered
    found = usable_versions(case)
    dialog = VersionsDialog(found)
    text = dialog.list.item(0).text()
    assert dialog.list.count() == 1 and dialog.chosen() is found[0]
    assert "Until today at" in text and "1 shape, end 20 s" in text
    now = dt.datetime(2026, 3, 2, 9, 0)
    assert when_in_words(dt.datetime(2026, 3, 1, 8, 5, 9), now) == "yesterday at 08:05:09"
    assert when_in_words(dt.datetime(2025, 12, 24, 8, 5, 9), now) == "24 December 2025 at 08:05:09"
