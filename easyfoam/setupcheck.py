"""Is everything on this computer that EasyFOAM needs? Said in plain words, with what to do about what is missing.

EasyFOAM is the window; OpenFOAM makes the meshes and does the calculations. On Windows, OpenFOAM lives inside
Linux (the Windows Subsystem for Linux, WSL), and a new computer has neither. The check goes through what is
needed in the order it has to be installed and gives, for whatever is missing, the commands to type and where.
"""

from __future__ import annotations

import importlib.util
import re
import subprocess
import sys
from dataclasses import dataclass

from easyfoam import external, movie, runtime

UBUNTU = "Ubuntu-24.04"
OPENFOAM = "openfoam2506"  # the version EasyFOAM is tested with
INSTALL_LINUX = (f"wsl --install -d {UBUNTU}",)
INSTALL_OPENFOAM = (
    "curl -s https://dl.openfoam.com/add-debian-repo.sh | sudo bash",
    f"sudo apt-get install -y {OPENFOAM}-default",
)
INSTALL_CAD_LIBRARIES = "sudo apt-get install -y libglu1-mesa libxft2 libxcursor1 libxinerama1"  # what gmsh loads
OTHER_LINUX = "https://develop.openfoam.com/Development/openfoam/-/wikis/precompiled"
PARAVIEW = "https://www.paraview.org/download/"

POWERSHELL = "PowerShell as administrator (right-click the Start button, then Terminal (Admin))"
LINUX_NAME = "Linux inside Windows (WSL)"


@dataclass(frozen=True)
class Item:
    """One thing EasyFOAM needs or can use, and how it stands on this computer."""

    name: str
    state: str  # "ok", "missing" (nothing can be meshed or run without it) or "optional" (only one function needs it)
    found: str  # what is there, in a sentence
    to_do: str = ""  # what to do about it
    commands: tuple[str, ...] = ()  # what to type
    where: str = ""  # where to type it


def ready(items: list[Item]) -> bool:
    """Meshes can be made and cases run: nothing that is needed is missing."""
    return all(item.state != "missing" for item in items)


def summary(items: list[Item]) -> str:
    missing = [item.name for item in items if item.state == "missing"]
    if not missing:
        return "Everything EasyFOAM needs is there."
    if len(missing) == 1:
        return f"One thing is missing: {missing[0]}."
    return f"{len(missing)} things are missing: {', '.join(missing)}. Start with the first."


def as_text(items: list[Item]) -> str:
    """The check as plain lines, for the command line and for a report: in ASCII, which every console takes."""
    marks = {"ok": "[ok]", "missing": "[missing]", "optional": "[optional]"}
    lines = []
    for item in items:
        lines.append(f"{marks[item.state]:<11}{item.name}: {item.found}")
        if item.to_do:
            lines.append(f"{'':<11}{item.to_do}")
        if item.commands:
            lines.append(f"{'':<11}Type in {item.where}:" if item.where else f"{'':<11}Type:")
            lines += [f"{'':<15}{command}" for command in item.commands]
    text = "\n".join([*lines, "", summary(items)])
    for curly, plain in (("\u201c", '"'), ("\u201d", '"'), ("\u2019", "'"), ("\u2026", "...")):
        text = text.replace(curly, plain)
    return text


def check_setup(platform: str | None = None, timeout: float = 20.0) -> list[Item]:
    """Everything EasyFOAM needs or can use, in the order to install it (never raises)."""
    platform = sys.platform if platform is None else platform
    needed = _on_windows(timeout) if platform == "win32" else _on_linux(timeout)
    return [*needed, _paraview(), *_parts()]


# --- OpenFOAM, and on Windows the Linux it lives in -------------------------------------------------------------


def _on_windows(timeout: float) -> list[Item]:
    try:
        distros = runtime.wsl_distros(timeout)
    except subprocess.TimeoutExpired:
        linux = Item(LINUX_NAME, "missing", f"It did not answer within {timeout:g} seconds.",
                     "Restart the computer and check again. If it still does not answer, run the command below.",
                     ("wsl --shutdown",), "PowerShell")  # fmt: skip
        return [linux, _openfoam_after_linux("OpenFOAM could not be looked for, because Linux did not answer.")]
    except (OSError, subprocess.SubprocessError):
        distros = []
    if not distros:
        linux = Item(
            LINUX_NAME, "missing", "No Linux was found on this computer.",
            "Run the command below and restart the computer if it asks for it. Ubuntu then opens by itself and "
            "asks for a user name and a password of your own choice. Remember the password: installing OpenFOAM asks for it.",
            INSTALL_LINUX, POWERSHELL,
        )  # fmt: skip
        return [linux, _openfoam_after_linux("It lives inside Linux, which is not there yet.")]
    linux = Item(LINUX_NAME, "ok", _listed(distros) + ".")
    return [linux, _openfoam(distros, timeout)]


def _on_linux(timeout: float) -> list[Item]:
    return [_openfoam([""], timeout)]


def _openfoam_after_linux(found: str) -> Item:
    return Item(
        "OpenFOAM", "missing", found,
        "Once Ubuntu is there, open it from the Start menu and run the two commands below, one after the other. "
        "The second downloads OpenFOAM, which takes a while.",
        INSTALL_OPENFOAM, "Ubuntu",
    )  # fmt: skip


def _openfoam(distros: list[str], timeout: float) -> Item:
    """The OpenFOAM installations in the distributions given ("" stands for this computer itself)."""
    working, broken = [], []
    for distro in distros:
        try:
            found = runtime.runtimes_in(distro, timeout)
        except (OSError, subprocess.SubprocessError):
            found = []
        for one in found:
            try:
                version, lacking = runtime.openfoam_answer(one, max(timeout, 30.0))
            except (OSError, subprocess.SubprocessError):
                version, lacking = "", []
            if version and not [tool for tool in lacking if tool != "mpirun"]:
                working.append((one, version, lacking))
            else:
                broken.append((one, version, lacking))
    place = _listed([d for d in distros if d]) or "this computer"
    terminal = next((d for d in distros if d), "") or "a terminal"
    opened = f"Open {terminal} from the Start menu" if distros != [""] else "Open a terminal"
    if working:
        notes = [f"{one.label}, version {version}" for one, version, _ in working]
        caution = _cautions(working)
        return Item("OpenFOAM", "ok", "; ".join(notes) + ".", caution)
    if broken:
        one, version, lacking = broken[0]
        why = "it does not start" if not version else f"it lacks {_listed(lacking)}"
        return Item(
            "OpenFOAM", "missing", f"{one.label} is there, but {why}.",
            f"{opened} and install it again with the commands below.", INSTALL_OPENFOAM, terminal,
        )  # fmt: skip
    return Item(
        "OpenFOAM", "missing", f"Not found in {place}.",
        f"{opened} and run the two commands below, one after the other. They ask for your Linux password, and the "
        f"second downloads OpenFOAM, which takes a while. They are for Ubuntu and Debian; for another Linux see "
        f"{OTHER_LINUX}",
        INSTALL_OPENFOAM, terminal,
    )  # fmt: skip


def _cautions(working: list) -> str:
    """What to know about installations that work: one without mpirun, or one EasyFOAM is not made for."""
    said = []
    if all("mpirun" in lacking for _, _, lacking in working):
        said.append("It runs on one processor only: for several, install MPI in Linux (sudo apt-get install -y "
                    "openmpi-bin).")  # fmt: skip
    if not any(_from_openfoam_com(one, version) for one, version, _ in working):
        said.append("EasyFOAM is made for the OpenFOAM of openfoam.com (such as v2506). The one found is another "
                    "kind, whose solvers have other names, so runs may fail.")  # fmt: skip
    return " ".join(said)


def _from_openfoam_com(one: runtime.Runtime, version: str) -> bool:
    """The versions of openfoam.com are named after year and month (v2506); those of openfoam.org are counted (12)."""
    return bool(re.fullmatch(r"v?\d{4}(\.\d+|_\d+)?", version.strip()))


def _listed(names: list[str]) -> str:
    names = [name for name in names if name]
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


# --- what only some functions need -------------------------------------------------------------------------------


def _paraview() -> Item:
    try:
        found = external.find_paraview()
    except OSError:
        found = None
    if found is not None:
        return Item("ParaView", "ok", f"{_paraview_name(found)}.")
    return Item("ParaView", "optional", "Not found. Only “Open in ParaView” needs it.",
                f"If you want it, get it from {PARAVIEW}")  # fmt: skip


def _paraview_name(path) -> str:
    """"ParaView 5.13.1" from the folder it was installed in, or the path itself."""
    for part in reversed(path.parts):
        named = re.match(r"ParaView[ -]?(\d+(?:\.\d+)*)", part)
        if named:
            return f"ParaView {named.group(1)}"
    return str(path)


def _has(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def _cad_reader(platform: str = sys.platform) -> str:
    """Whether gmsh can read CAD files: "ok", "missing", or "no libraries" when Linux lacks what it loads."""
    if not _has("gmsh"):
        return "missing"
    if platform != "win32":  # on Windows it brings everything it needs
        try:
            importlib.import_module("gmsh")
        except OSError:
            return "no libraries"
        except ImportError:
            return "missing"
    return "ok"


def _parts() -> list[Item]:
    """The parts of EasyFOAM that are installed apart; the installed program for Windows has them all."""
    videos = (Item("Videos (MP4)", "ok", "The encoder is there.") if movie.mp4_ready() else
              Item("Videos (MP4)", "optional", "The encoder is not installed. Animations can still be saved as GIF.",
                   "To save MP4 too:", ("pip install imageio-ffmpeg",), "the environment EasyFOAM runs in"))  # fmt: skip
    cad = {
        "ok": Item("CAD files (STEP, IGES)", "ok", "The reader is there."),
        "missing": Item("CAD files (STEP, IGES)", "optional", "The reader is not installed. STL files can still be read.",
                        "To read STEP and IGES too:", ("pip install gmsh",), "the environment EasyFOAM runs in"),
        "no libraries": Item("CAD files (STEP, IGES)", "optional",
                             "The reader is there but does not start: Linux lacks libraries it needs. "
                             "STL files can still be read.",
                             "To read STEP and IGES too:", (INSTALL_CAD_LIBRARIES,), "a terminal"),
    }[_cad_reader()]  # fmt: skip
    return [videos, cad]
