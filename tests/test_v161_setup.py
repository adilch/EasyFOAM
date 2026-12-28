"""0.16.1: the set-up check says what EasyFOAM needs, what is there and what to type for what is not."""

import subprocess
from pathlib import Path

import pytest

from easyfoam import setupcheck
from easyfoam.runtime import Runtime
from easyfoam.setupcheck import INSTALL_LINUX, INSTALL_OPENFOAM, as_text, check_setup, ready, summary

UBUNTU = Runtime("wsl", "openfoam2506 (WSL: Ubuntu-24.04)", "/usr/lib/openfoam/openfoam2506/etc/bashrc", "Ubuntu-24.04")


def computer(monkeypatch, distros=("Ubuntu-24.04",), runtimes=(UBUNTU,), answer=("v2506", []), paraview=None,
             mp4=True, cad=True):  # fmt: skip
    """A computer as the check sees it: what WSL lists, what OpenFOAM answers, and which parts are installed."""

    def wsl_distros(timeout=20.0):
        if isinstance(distros, Exception):
            raise distros
        return list(distros)

    def openfoam_answer(runtime, timeout=30.0):
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(setupcheck.runtime, "wsl_distros", wsl_distros)
    monkeypatch.setattr(setupcheck.runtime, "runtimes_in", lambda distro="", timeout=20.0: list(runtimes))
    monkeypatch.setattr(setupcheck.runtime, "openfoam_answer", openfoam_answer)
    monkeypatch.setattr(setupcheck.external, "find_paraview", lambda: paraview)
    monkeypatch.setattr(setupcheck.movie, "mp4_ready", lambda: mp4)
    monkeypatch.setattr(setupcheck, "_cad_reader", lambda: "ok" if cad else "missing")


def by_name(items):
    return {item.name: item for item in items}


def test_a_computer_with_everything(monkeypatch):
    computer(monkeypatch, paraview=Path("C:/Program Files/ParaView 5.13.1/bin/paraview.exe"))
    items = check_setup("win32")
    assert [item.name for item in items] == [
        "Linux inside Windows (WSL)", "OpenFOAM", "ParaView", "Videos (MP4)", "CAD files (STEP, IGES)",
    ]  # fmt: skip
    assert all(item.state == "ok" and not item.commands for item in items)
    found = by_name(items)
    assert found["Linux inside Windows (WSL)"].found == "Ubuntu-24.04."
    assert found["OpenFOAM"].found == "openfoam2506 (WSL: Ubuntu-24.04), version v2506."
    assert found["ParaView"].found == "ParaView 5.13.1."
    assert ready(items) and summary(items) == "Everything EasyFOAM needs is there."


@pytest.mark.parametrize("distros", [(), OSError("no wsl.exe")])
def test_a_new_computer_has_no_linux_yet(monkeypatch, distros):
    computer(monkeypatch, distros=distros, runtimes=())
    linux, openfoam = check_setup("win32")[:2]
    assert linux.state == "missing" and linux.commands == INSTALL_LINUX and "administrator" in linux.where
    assert "restart" in linux.to_do and "password" in linux.to_do
    assert openfoam.state == "missing" and openfoam.commands == INSTALL_OPENFOAM and openfoam.where == "Ubuntu"
    assert "Once Ubuntu is there" in openfoam.to_do  # the whole recipe is there from the start
    items = check_setup("win32")
    assert not ready(items)
    assert summary(items) == ("2 things are missing: Linux inside Windows (WSL), OpenFOAM. Start with the first.")


def test_linux_that_does_not_answer(monkeypatch):
    computer(monkeypatch, distros=subprocess.TimeoutExpired("wsl.exe", 20))
    linux, openfoam = check_setup("win32")[:2]
    assert linux.state == "missing" and "did not answer within 20 seconds" in linux.found
    assert linux.commands == ("wsl --shutdown",) and "Restart" in linux.to_do
    assert openfoam.state == "missing" and "did not answer" in openfoam.found


def test_linux_without_openfoam(monkeypatch):
    computer(monkeypatch, runtimes=())
    linux, openfoam = check_setup("win32")[:2]
    assert linux.state == "ok"
    assert openfoam.state == "missing" and openfoam.found == "Not found in Ubuntu-24.04."
    assert openfoam.commands == INSTALL_OPENFOAM and openfoam.where == "Ubuntu-24.04"
    assert openfoam.to_do.startswith("Open Ubuntu-24.04 from the Start menu")
    assert summary(check_setup("win32")) == "One thing is missing: OpenFOAM."


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        (("", ["blockMesh", "snappyHexMesh", "interFoam"]), "it does not start"),
        (("v2506", ["snappyHexMesh", "interFoam"]), "it lacks snappyHexMesh and interFoam"),
        (subprocess.TimeoutExpired("wsl.exe", 30), "it does not start"),
    ],
)
def test_an_openfoam_that_is_there_but_does_not_work(monkeypatch, answer, why):
    computer(monkeypatch, answer=answer)
    openfoam = by_name(check_setup("win32"))["OpenFOAM"]
    assert openfoam.state == "missing"
    assert openfoam.found == f"openfoam2506 (WSL: Ubuntu-24.04) is there, but {why}."
    assert "install it again" in openfoam.to_do and openfoam.commands == INSTALL_OPENFOAM


def test_an_openfoam_without_mpi_works_on_one_processor(monkeypatch):
    computer(monkeypatch, answer=("v2506", ["mpirun"]))
    openfoam = by_name(check_setup("win32"))["OpenFOAM"]
    assert openfoam.state == "ok" and "one processor only" in openfoam.to_do and "openmpi-bin" in openfoam.to_do


@pytest.mark.parametrize(("version", "made_for"), [("v2506", True), ("v2412", True), ("2506", True), ("12", False),
                                                    ("dev", False), ("v2506_1", True)])  # fmt: skip
def test_the_openfoam_of_the_foundation_is_said_to_be_another_kind(monkeypatch, version, made_for):
    computer(monkeypatch, answer=(version, []))
    openfoam = by_name(check_setup("win32"))["OpenFOAM"]
    assert openfoam.state == "ok"  # it is there; whether its solvers answer to the same names is another matter
    assert ("openfoam.com" in openfoam.to_do) is not made_for


def test_on_linux_openfoam_is_looked_for_on_the_computer_itself(monkeypatch):
    here = Runtime("posix", "openfoam2506 (this computer)", "/usr/lib/openfoam/openfoam2506/etc/bashrc")
    computer(monkeypatch, distros=AssertionError("WSL is not asked on Linux"), runtimes=(here,))
    items = check_setup("linux")
    assert [item.name for item in items][:2] == ["OpenFOAM", "ParaView"]
    assert items[0].found == "openfoam2506 (this computer), version v2506."
    computer(monkeypatch, distros=AssertionError("WSL is not asked on Linux"), runtimes=())
    openfoam = check_setup("linux")[0]
    assert openfoam.state == "missing" and openfoam.found == "Not found in this computer."
    assert openfoam.to_do.startswith("Open a terminal") and openfoam.where == "a terminal"
    assert "wikis/precompiled" in openfoam.to_do  # other kinds of Linux than Ubuntu and Debian


def test_what_only_some_functions_need_does_not_stand_in_the_way(monkeypatch):
    computer(monkeypatch, paraview=None, mp4=False, cad=False)
    found = by_name(check_setup("win32"))
    assert [found[name].state for name in ("ParaView", "Videos (MP4)", "CAD files (STEP, IGES)")] == ["optional"] * 3
    assert "paraview.org" in found["ParaView"].to_do
    assert found["Videos (MP4)"].commands == ("pip install imageio-ffmpeg",) and "GIF" in found["Videos (MP4)"].found
    assert found["CAD files (STEP, IGES)"].commands == ("pip install gmsh",)
    assert ready(list(found.values()))


def test_a_cad_reader_that_linux_cannot_load_is_not_said_to_be_there(monkeypatch):
    def import_module(name):
        raise OSError("libGLU.so.1: cannot open shared object file: No such file or directory")

    monkeypatch.setattr(setupcheck, "_has", lambda module: True)
    monkeypatch.setattr(setupcheck.importlib, "import_module", import_module)
    assert setupcheck._cad_reader("linux") == "no libraries"
    assert setupcheck._cad_reader("win32") == "ok"  # there it brings its libraries along: nothing is loaded to find out
    monkeypatch.setattr(setupcheck, "_has", lambda module: False)
    assert setupcheck._cad_reader("linux") == "missing"

    monkeypatch.setattr(setupcheck, "_cad_reader", lambda: "no libraries")
    cad = by_name(setupcheck._parts())["CAD files (STEP, IGES)"]
    assert cad.state == "optional" and "does not start" in cad.found and "STL" in cad.found
    assert "libglu1-mesa" in cad.commands[0] and cad.where == "a terminal"


def test_a_cad_file_says_what_is_wrong_when_its_reader_does_not_load(tmp_path, monkeypatch):
    import builtins

    from easyfoam.geometry import import_cad

    real_import = builtins.__import__

    def broken_gmsh(name, *args, **kwargs):
        if name == "gmsh":
            raise OSError("libGLU.so.1: cannot open shared object file")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", broken_gmsh)
    (tmp_path / "x.step").write_text("ISO-10303-21;")
    with pytest.raises(RuntimeError, match="does not load: libGLU.*check-setup"):
        import_cad(tmp_path / "case", tmp_path / "x.step")


def test_the_check_as_text_gives_the_commands_and_where_to_type_them(monkeypatch):
    computer(monkeypatch, distros=(), runtimes=(), paraview=None)
    text = as_text(check_setup("win32"))
    lines = text.splitlines()
    assert lines[0] == "[missing]  Linux inside Windows (WSL): No Linux was found on this computer."
    assert "           Type in PowerShell as administrator (right-click the Start button, then Terminal (Admin)):" in lines
    assert "               wsl --install -d Ubuntu-24.04" in lines
    assert "           Type in Ubuntu:" in lines
    assert "               sudo apt-get install -y openfoam2506-default" in lines
    assert any(line.startswith("[optional] ParaView: Not found.") for line in lines)
    assert '[optional] ParaView: Not found. Only "Open in ParaView" needs it.' in lines
    assert lines[-1].startswith("2 things are missing") and text.isascii()  # any console and any file can take it


def test_the_check_never_raises(monkeypatch):
    computer(monkeypatch, distros=subprocess.CalledProcessError(1, "wsl.exe"))
    monkeypatch.setattr(setupcheck.external, "find_paraview", lambda: (_ for _ in ()).throw(OSError("no such drive")))
    items = check_setup("win32")
    assert items[0].state == "missing" and by_name(items)["ParaView"].state == "optional"


def test_wsl_without_a_distribution_lists_none(monkeypatch):
    """Without a distribution WSL answers with an error and a sentence, which is not the name of one."""
    from easyfoam import runtime

    sentence = "Windows Subsystem for Linux has no installed distributions.\r\n".encode("utf-16-le")
    answers = iter([subprocess.CompletedProcess([], 4294967295, sentence, b""),
                    subprocess.CompletedProcess([], 0, "Ubuntu-24.04\r\ndocker-desktop\r\n".encode("utf-16-le"), b"")])  # fmt: skip
    monkeypatch.setattr(runtime.subprocess, "run", lambda *a, **k: next(answers))
    assert runtime.wsl_distros() == []
    assert runtime.wsl_distros() == ["Ubuntu-24.04"]


def test_what_openfoam_answers_is_read_from_its_lines(monkeypatch):
    from easyfoam import runtime

    asked = {}

    def run(argv, input=None, **_kwargs):
        asked["argv"], asked["script"] = argv, input.decode()
        return subprocess.CompletedProcess(argv, 0, b"version=v2506\nmissing=mpirun\n", b"")

    monkeypatch.setattr(runtime.subprocess, "run", run)
    assert runtime.openfoam_answer(UBUNTU) == ("v2506", ["mpirun"])
    assert asked["argv"] == ["wsl.exe", "-d", "Ubuntu-24.04", "-e", "bash", "-s"]  # no second shell reads the script
    assert asked["script"].startswith("source /usr/lib/openfoam/openfoam2506/etc/bashrc")
    assert "echo version=$WM_PROJECT_VERSION" in asked["script"]
    here = Runtime("posix", "openfoam2506 (this computer)", "/opt/openfoam/etc/bashrc")
    assert runtime.openfoam_answer(here) == ("v2506", ["mpirun"]) and asked["argv"] == ["bash", "-s"]
