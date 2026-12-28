"""0.16.1: the set-up check in the window: its dialog, the OpenFOAM menu, the status bar and the first start."""

import pytest

from easyfoam.runtime import Runtime
from easyfoam.setupcheck import INSTALL_LINUX, INSTALL_OPENFOAM, Item

pytest.importorskip("PySide6")

NEW_COMPUTER = [
    Item("Linux inside Windows (WSL)", "missing", "No Linux was found on this computer.", "Run the command below.",
         INSTALL_LINUX, "PowerShell as administrator"),  # fmt: skip
    Item("OpenFOAM", "missing", "It lives inside Linux, which is not there yet.", "Once Ubuntu is there, run these.",
         INSTALL_OPENFOAM, "Ubuntu"),  # fmt: skip
    Item("ParaView", "optional", "Not found. Only “Open in ParaView” needs it.", "If you want it, get it from paraview.org"),
    Item("Videos (MP4)", "ok", "The encoder is there."),
]
ALL_THERE = [Item("Linux inside Windows (WSL)", "ok", "Ubuntu-24.04."),
             Item("OpenFOAM", "ok", "openfoam2506 (WSL: Ubuntu-24.04), version v2506.")]  # fmt: skip
UBUNTU = Runtime("wsl", "openfoam2506 (WSL: Ubuntu-24.04)", "/usr/lib/openfoam/openfoam2506/etc/bashrc", "Ubuntu-24.04")


def make_window():
    from easyfoam.gui.main_window import MainWindow

    return MainWindow(enable_3d=False, detect=False)


def menu_texts(menu):
    return [action.text() for action in menu.actions() if not action.isSeparator()]


def test_the_dialog_says_what_is_missing_and_what_to_type(qapp):
    from easyfoam.gui.setupcheck import SetupDialog

    dialog = SetupDialog(items=NEW_COMPUTER)
    assert [row.name.text() for row in dialog.rows] == ["Linux inside Windows (WSL)", "OpenFOAM", "ParaView", "Videos (MP4)"]
    assert [row.mark.accessibleName() for row in dialog.rows] == ["missing", "missing", "not there, not needed", "there"]
    linux, openfoam, paraview, videos = dialog.rows
    assert linux.commands.toPlainText() == "wsl --install -d Ubuntu-24.04"
    assert openfoam.commands.toPlainText().splitlines() == list(INSTALL_OPENFOAM)
    assert paraview.commands is None and paraview.to_do.text().startswith("If you want it")
    assert videos.commands is None and videos.to_do is None
    assert dialog.result.text() == ("2 things are missing: Linux inside Windows (WSL), OpenFOAM. Start with the first.")


def test_the_commands_are_copied_with_one_click(qapp):
    from PySide6.QtGui import QGuiApplication

    from easyfoam.gui.setupcheck import SetupDialog

    dialog = SetupDialog(items=NEW_COMPUTER)
    QGuiApplication.clipboard().setText("something else")
    dialog.rows[1].copy.click()
    assert QGuiApplication.clipboard().text() == "\n".join(INSTALL_OPENFOAM)
    assert dialog.rows[1].copy.text().strip() == "Copied"


def test_a_check_that_finds_everything_says_so(qapp):
    from easyfoam.gui.setupcheck import SetupDialog

    dialog = SetupDialog(items=NEW_COMPUTER)
    dialog.show_items(ALL_THERE)  # after "Check again"
    assert [row.name.text() for row in dialog.rows] == ["Linux inside Windows (WSL)", "OpenFOAM"]
    assert dialog.result.text() == "Everything EasyFOAM needs is there."
    assert all(row.commands is None for row in dialog.rows)


def test_check_again_looks_in_a_thread_and_tells_the_window(qapp, monkeypatch):
    from easyfoam.gui import setupcheck as gui_check

    monkeypatch.setattr(gui_check, "check_setup", lambda: list(ALL_THERE))
    dialog = gui_check.SetupDialog(items=NEW_COMPUTER)
    told = []
    dialog.checked.connect(told.append)
    dialog.again.click()
    assert not dialog.again.isEnabled() and dialog.result.text() == "Looking at this computer…"
    dialog.again.click()  # a second click while it looks starts nothing more
    dialog._thread.wait(5000)
    qapp.processEvents()
    assert told == [ALL_THERE] and dialog.again.isEnabled()
    assert dialog.result.text() == "Everything EasyFOAM needs is there."


def test_closing_the_dialog_while_it_looks_leaves_the_check_to_end_by_itself(qapp, monkeypatch):
    import threading

    from easyfoam.gui import setupcheck as gui_check

    go_on = threading.Event()

    def slow():
        go_on.wait(5)
        return list(ALL_THERE)

    monkeypatch.setattr(gui_check, "check_setup", slow)
    dialog = gui_check.SetupDialog()  # looks at once
    dialog.show()
    thread = dialog._thread
    assert thread is not None and thread.isRunning() and thread.parent() is None
    dialog.close()
    assert dialog._thread is None and thread in gui_check._looking  # kept until it ends, whatever becomes of the dialog
    go_on.set()
    assert thread.wait(5000)
    qapp.processEvents()
    assert thread not in gui_check._looking
    assert dialog.rows == []  # nothing was shown in a dialog that is closed


def test_the_openfoam_menu_has_the_check(qapp):
    window = make_window()
    assert menu_texts(window.runtime_menu) == ["No OpenFOAM installation found", "Search again", "Check the set-up…"]
    shown = []
    window.check_setup = lambda *a, **k: shown.append("check")
    window._fill_runtime_menu()
    window.runtime_menu.actions()[-1].trigger()
    assert shown == ["check"]
    window.close()


def test_the_status_bar_leads_to_the_check_while_openfoam_is_missing(qapp):
    window = make_window()
    window._runtimes_found([])
    assert "not found" in window.runtime_label.text() and "Check the set-up" in window.runtime_label.text()
    shown = []
    window.check_setup = lambda *a, **k: shown.append("check")
    window.runtime_label.linkActivated.emit("check")
    assert shown == ["check"]
    window._runtimes_found([UBUNTU])
    assert window.runtime_label.text() == "OpenFOAM: openfoam2506 (WSL: Ubuntu-24.04)"
    window.close()


def offered(window, found, monkeypatch):
    """Whether the window shows the check by itself when its search for OpenFOAM ends with ``found``."""
    shown = []
    monkeypatch.setattr(window, "check_setup", lambda at_start=False, items=None: shown.append(at_start))
    window._runtimes_found(found)
    return shown


def test_a_new_computer_is_shown_the_check_at_the_start(qapp, monkeypatch):
    from easyfoam.gui import state

    state.save_setup_check_at_start(True)
    window = make_window()
    assert offered(window, [], monkeypatch) == []  # this window did not search by itself (a test, a picture)
    window._offer_setup_check = True  # as after MainWindow(detect=True)
    assert offered(window, [], monkeypatch) == [True]
    assert offered(window, [], monkeypatch) == []  # once: "Search again" does not bring it up again
    window._offer_setup_check = True
    assert offered(window, [UBUNTU], monkeypatch) == []  # OpenFOAM is there: nothing to say
    window.close()


def test_the_check_at_the_start_can_be_turned_off(qapp, monkeypatch):
    from easyfoam.gui import state
    from easyfoam.gui.setupcheck import SetupDialog

    state.save_setup_check_at_start(True)
    dialog = SetupDialog(items=NEW_COMPUTER, at_start=True)
    assert dialog.at_start.isChecked() and not dialog.at_start.isHidden()
    dialog.at_start.setChecked(False)
    assert state.load_setup_check_at_start() is False
    window = make_window()
    window._offer_setup_check = True
    assert offered(window, [], monkeypatch) == []
    window.close()
    again = SetupDialog(items=NEW_COMPUTER)  # opened from the menu: the box is there to turn it on again
    assert not again.at_start.isHidden() and not again.at_start.isChecked()
    state.save_setup_check_at_start(True)
    assert SetupDialog(items=NEW_COMPUTER).at_start.isHidden()  # nothing to decide when opened by hand


def test_meshing_without_openfoam_opens_the_check_instead_of_a_bare_warning(qapp, tmp_path, monkeypatch):
    from easyfoam.examples import EXAMPLES

    window = make_window()
    project = EXAMPLES["cavity"]("cavity")
    project.save(tmp_path / "cavity")
    window.open_project(tmp_path / "cavity")
    shown = []
    monkeypatch.setattr(window, "check_setup", lambda at_start=False, items=None: shown.append("check"))
    started = []
    monkeypatch.setattr(window, "_start", lambda *a, **k: started.append(a))
    window.generate_mesh(ask=False)
    assert shown == ["check"] and started == []
    assert "OpenFOAM was not found" in window.statusBar().currentMessage()
    window.close()


def test_the_window_opens_one_check_and_takes_openfoam_once_it_is_found(qapp, monkeypatch):
    from easyfoam.gui import setupcheck as gui_check

    window = make_window()
    window.check_setup(items=NEW_COMPUTER)
    dialog = window._setup_dialog
    assert isinstance(dialog, gui_check.SetupDialog) and not dialog.isModal()
    window.check_setup(items=NEW_COMPUTER)
    assert window._setup_dialog is dialog  # the one that is open comes to the front
    searched = []
    monkeypatch.setattr(window, "detect_runtimes", lambda: searched.append("search"))
    dialog.checked.emit(NEW_COMPUTER)
    assert searched == []  # still missing: nothing to look for
    dialog.checked.emit(ALL_THERE)
    assert searched == ["search"]  # installed meanwhile: taken without a restart
    dialog.close()
    assert window._setup_dialog is None
    window.close()


def test_the_command_line_has_the_check_too(monkeypatch, capsys):
    from easyfoam import cli, setupcheck

    monkeypatch.setattr(setupcheck, "check_setup", lambda: list(ALL_THERE))
    assert cli.main(["check-setup"]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == "Everything EasyFOAM needs is there."
    monkeypatch.setattr(setupcheck, "check_setup", lambda: list(NEW_COMPUTER))
    assert cli.main(["check-setup"]) == 1
    out = capsys.readouterr().out
    assert "    wsl --install -d Ubuntu-24.04" in out and out.isascii()
