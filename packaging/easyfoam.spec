# -*- mode: python ; coding: utf-8 -*-
# PyInstaller recipe for the Windows program: the folder dist/EasyFOAM with EasyFOAM.exe (the window) and
# easyfoam-cli.exe (the commands). Run it through packaging/build.py, which makes the icon and the version
# information this recipe expects.
import os
from pathlib import Path

ROOT = Path(SPECPATH).parent  # noqa: F821  (SPECPATH is given by PyInstaller)
MADE = Path(os.environ.get("EASYFOAM_PACKAGE_DIR", ROOT / "build" / "package"))
ICON, VERSION = MADE / "easyfoam.ico", MADE / "version_info.txt"
for needed in (ICON, VERSION):
    if not needed.is_file():
        raise SystemExit(f"{needed} is missing: build with  python packaging/build.py")

# what the program reads from files beside its code
datas = [
    (str(ROOT / "easyfoam" / "gui" / "icons"), "easyfoam/gui/icons"),
    (str(ROOT / "docs" / "index.html"), "docs"),  # the tutorials, for the "?" of each step without the internet
    (str(ROOT / "docs" / "assets"), "docs/assets"),
    (str(ROOT / "docs" / "tutorials"), "docs/tutorials"),
    (str(ROOT / "LICENSE"), "."),
]
# never part of the program, whatever the environment it is built in has installed
excludes = ["tkinter", "pytest", "_pytest", "IPython", "ruff", "PyQt5", "PyQt6", "PySide2", "website", "tests",
            "PIL._avif"]  # the last: 7 MB for a kind of picture EasyFOAM neither reads nor writes


def loaded(files: list) -> list:
    """Without Qt's translations: the program speaks English only and never loads them."""
    return [entry for entry in files if "/translations/" not in entry[0].replace("\\", "/")]


def analysed(script: str) -> Analysis:  # noqa: F821
    return Analysis(  # noqa: F821
        [str(ROOT / "packaging" / script)],
        pathex=[str(ROOT)],
        datas=datas,
        hiddenimports=["gmsh", "imageio_ffmpeg", "PIL.Image"],  # imported only when a CAD file or a video is asked for
        excludes=excludes,
        noarchive=False,
    )


def program(analysis, name: str, console: bool) -> EXE:  # noqa: F821
    return EXE(  # noqa: F821
        PYZ(analysis.pure),  # noqa: F821
        analysis.scripts,
        [],
        exclude_binaries=True,
        name=name,
        console=console,
        icon=str(ICON),
        version=str(VERSION),
        upx=False,  # packed programs are what virus scanners distrust most
    )


window, commands = analysed("entry_gui.py"), analysed("entry_cli.py")
COLLECT(  # noqa: F821
    program(window, "EasyFOAM", console=False),
    window.binaries,
    loaded(window.datas),
    program(commands, "easyfoam-cli", console=True),
    commands.binaries,
    loaded(commands.datas),
    upx=False,
    name="EasyFOAM",
)
