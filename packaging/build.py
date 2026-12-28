"""Build the Windows program and its installer.

    python packaging/build.py                  # dist/EasyFOAM/ and dist/EasyFOAM-<version>-setup.exe
    python packaging/build.py --no-installer   # the folder only
    python packaging/build.py --no-test        # without starting what was built
    python packaging/build.py --no-freeze      # the installer from the folder built before
    python packaging/build.py --try-installer  # also install it into a scratch folder, start that, and uninstall it

It runs in an environment that has EasyFOAM with all its parts and PyInstaller:

    uv venv --python 3.13 build/freeze-venv
    uv pip install --python build/freeze-venv/Scripts/python.exe -e ".[gui,cad,movie,package]"
    build/freeze-venv/Scripts/python.exe packaging/build.py

The installer is made by Inno Setup 6 (https://jrsoftware.org/isinfo.php), when it is installed. What comes out is
tried before it is called done: the commands answer, and the window comes up and draws itself.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGING = ROOT / "packaging"
ICON_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
#: tools of the build itself and of testing, whose licences do not travel with the program
NOT_SHIPPED = {"pyinstaller", "pyinstaller-hooks-contrib", "altgraph", "pefile", "pywin32-ctypes", "setuptools", "pip",
               "wheel", "pytest", "pytest-github-actions-annotate-failures", "pluggy", "iniconfig", "ruff",
               "easyfoam"}  # fmt: skip


def version() -> str:
    """The version of the program, as its own code states it."""
    text = (ROOT / "easyfoam" / "__init__.py").read_text(encoding="utf-8")
    return re.search(r'__version__ = "([^"]+)"', text).group(1)


def version_numbers(text: str) -> tuple[int, int, int, int]:
    """Four numbers, as Windows wants them: "0.16.1" is (0, 16, 1, 0)."""
    numbers = [int(n) for n in re.findall(r"\d+", text)][:4]
    return tuple(numbers + [0] * (4 - len(numbers)))


def version_info(text: str) -> str:
    """What the properties of the .exe files say in Windows."""
    numbers = version_numbers(text)
    return f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}, mask=0x3F, flags=0x0, OS=0x40004, fileType=0x1,
                    subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'The EasyFOAM project'),
      StringStruct('FileDescription', 'EasyFOAM'),
      StringStruct('FileVersion', '{text}'),
      StringStruct('InternalName', 'EasyFOAM'),
      StringStruct('LegalCopyright', 'GNU General Public License v3 or later'),
      StringStruct('OriginalFilename', 'EasyFOAM.exe'),
      StringStruct('ProductName', 'EasyFOAM'),
      StringStruct('ProductVersion', '{text}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""


def make_icon(target: Path) -> None:
    """The logo as a Windows icon, in every size Windows asks for."""
    from PIL import Image
    from PySide6.QtCore import QByteArray, Qt
    from PySide6.QtGui import QGuiApplication, QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    _app = QGuiApplication.instance() or QGuiApplication(["easyfoam-build", "-platform", "offscreen"])  # no window
    renderer = QSvgRenderer(QByteArray((ROOT / "easyfoam" / "gui" / "icons" / "easyfoam.svg").read_bytes()))
    pictures = []
    for side in ICON_SIZES:
        image = QImage(side, side, QImage.Format.Format_RGBA8888)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        renderer.render(painter)
        painter.end()
        pictures.append(Image.frombytes("RGBA", (side, side), bytes(image.constBits())))
    target.parent.mkdir(parents=True, exist_ok=True)
    pictures[-1].save(target, format="ICO", append_images=pictures[:-1], sizes=[(side, side) for side in ICON_SIZES])


def freeze(dist: Path, work: Path, made: Path) -> Path:
    """Run PyInstaller; the folder with the program comes back."""
    env = {**os.environ, "EASYFOAM_PACKAGE_DIR": str(made)}
    subprocess.run(
        [sys.executable, "-m", "PyInstaller", str(PACKAGING / "easyfoam.spec"), "--noconfirm", "--distpath", str(dist),
         "--workpath", str(work / "pyinstaller")],
        check=True, cwd=ROOT, env=env,
    )  # fmt: skip
    return dist / "EasyFOAM"


def licence_name(dist) -> str:
    """What a library says its licence is, in a few words."""
    stated = dist.metadata.get("License-Expression")
    if stated:
        return stated
    approved = [c.split(" :: ")[-1] for c in dist.metadata.get_all("Classifier") or [] if c.startswith("License :: ")]
    if approved:
        return ", ".join(approved)
    stated = (dist.metadata.get("License") or "").strip()
    return stated if stated and "\n" not in stated and len(stated) <= 60 else "see its folder"


def collect_licences(program: Path) -> int:
    """The licences of the libraries packed with the program, each in a folder of its own, and a list of them."""
    folder = program / "licenses"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    listed = []
    for dist in sorted(metadata.distributions(), key=lambda d: (d.metadata["Name"] or "").lower()):
        name = dist.metadata["Name"] or ""
        if not name or name.lower().replace("_", "-") in NOT_SHIPPED:
            continue
        listed.append(f"{name} {dist.version}: {licence_name(dist)}")
        for file in dist.files or []:
            parts = [part.lower() for part in file.parts]
            in_info = any(part.endswith(".dist-info") for part in parts)
            wanted = re.match(r"(licen[cs]e|copying|notice|authors)", parts[-1]) or "licenses" in parts
            if in_info and wanted and "commercial" not in parts[-1]:  # Qt is used under the LGPL, not bought
                source = Path(dist.locate_file(file))
                if source.is_file():
                    target = folder / f"{name}-{dist.version}" / file.name
                    target.parent.mkdir(exist_ok=True)
                    shutil.copyfile(source, target)
    python_licence = Path(sys.base_prefix) / "LICENSE.txt"
    if python_licence.is_file():
        (folder / "Python").mkdir(exist_ok=True)
        shutil.copyfile(python_licence, folder / "Python" / "LICENSE.txt")
    listed.append(f"Python {sys.version.split()[0]}: PSF-2.0")
    for text in sorted((PACKAGING / "licenses").glob("*.txt")):  # texts the libraries name without bringing them
        shutil.copyfile(text, folder / text.name)
    (folder / "README.txt").write_text(
        "EasyFOAM is free software under the GNU General Public License, version 3 or later: see the file LICENSE\n"
        "in the _internal folder beside this one. Its source code is at https://github.com/adilch/EasyFOAM\n\n"
        "The program is packed together with the libraries listed below. What each one says about its licence\n"
        "is in the folder that carries its name; the source code of each is at the address its page\n"
        "https://pypi.org/project/<name>/ gives.\n\n"
        "- Qt and PySide6 are used under the GNU Lesser General Public License, version 3 (LGPL-3.0.txt here,\n"
        "  which adds to the GNU General Public License in the file LICENSE). Source: https://code.qt.io\n"
        "- gmsh, which reads CAD files, is under the GNU General Public License, version 2 or later, and is\n"
        "  used here under version 3. Source: https://gmsh.info\n"
        "- ffmpeg, the video encoder that comes with imageio-ffmpeg, is under the GNU General Public License.\n"
        "  Source and terms: https://ffmpeg.org/legal.html\n\n"
        + "\n".join(listed) + "\n",
        encoding="utf-8",
    )  # fmt: skip
    return len(listed)


def try_out(program: Path) -> None:
    """Start what was built: the commands answer, and the window comes up, draws itself and closes."""
    cli, window = program / "easyfoam-cli.exe", program / "EasyFOAM.exe"
    said = subprocess.run([str(cli), "--version"], capture_output=True, text=True, timeout=120)
    if said.returncode != 0 or version() not in said.stdout:
        raise SystemExit(f"easyfoam-cli --version said: {said.stdout!r} {said.stderr!r}")
    with tempfile.TemporaryDirectory(prefix="easyfoam-built-") as scratch:
        case = Path(scratch) / "weir"
        steps = (["new", str(case), "--example", "weir"], ["write", str(case)])
        for arguments in steps:
            done = subprocess.run([str(cli), *arguments], capture_output=True, text=True, timeout=300)
            if done.returncode != 0:
                raise SystemExit(f"easyfoam-cli {' '.join(arguments)} failed:\n{done.stdout}\n{done.stderr}")
        if not (case / "system" / "blockMeshDict").is_file():
            raise SystemExit("easyfoam-cli write did not write system/blockMeshDict")
        picture = Path(scratch) / "window.png"
        # on the real screen, as someone who installed it sees it: the 3D view cannot draw without one
        env = {name: value for name, value in os.environ.items() if name != "QT_QPA_PLATFORM"}
        env["EASYFOAM_STATE_FILE"] = str(Path(scratch) / "state.json")
        try:
            shown = subprocess.run([str(window), str(case), "--snapshot", str(picture), "--delay", "6000"],
                                   capture_output=True, timeout=300, env=env)  # fmt: skip
            code = shown.returncode
        except subprocess.TimeoutExpired:
            code = "none: it did not end within five minutes"
        log = Path(scratch) / "easyfoam.log"
        if code != 0 or not picture.is_file() or picture.stat().st_size < 20_000:
            size = picture.stat().st_size if picture.is_file() else 0
            said = log.read_text(encoding="utf-8", errors="replace")[-3000:] if log.is_file() else "(it wrote no log)"
            raise SystemExit(f"EasyFOAM.exe did not draw its window: exit code {code}, picture of {size} bytes\n{said}")
        kept = program.parent / "window-of-the-built-program.png"
        shutil.copyfile(picture, kept)
    print(f"[build] tried out: the commands answer and the window draws itself ({kept})")


def find_inno_setup() -> Path | None:
    on_path = shutil.which("ISCC") or shutil.which("iscc")
    if on_path:
        return Path(on_path)
    roots = [os.environ.get(name, "") for name in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
    for root in filter(None, roots):
        for folder in (Path(root), Path(root) / "Programs"):
            found = folder / "Inno Setup 6" / "ISCC.exe"
            if found.is_file():
                return found
    return None


def make_installer(program: Path, dist: Path, made: Path) -> Path:
    compiler = find_inno_setup()
    if compiler is None:
        raise SystemExit("Inno Setup 6 was not found (https://jrsoftware.org/isinfo.php); or build with --no-installer")
    subprocess.run(
        [str(compiler), f"/DAppVersion={version()}", f"/DSourceDir={program}", f"/DOutputDir={dist}",
         f"/DIconFile={made / 'easyfoam.ico'}", "/Qp", str(PACKAGING / "easyfoam.iss")],
        check=True, cwd=ROOT,
    )  # fmt: skip
    installer = dist / f"EasyFOAM-{version()}-setup.exe"
    digest = hashlib.sha256(installer.read_bytes()).hexdigest()
    Path(f"{installer}.sha256").write_text(f"{digest}  {installer.name}\n", encoding="utf-8")
    print(f"[build] {installer} ({installer.stat().st_size / 1e6:.0f} MB)\n[build] SHA-256 {digest}")
    return installer


def try_installer(installer: Path) -> None:
    """Install into a scratch folder without a question, start what was installed, and take it away again.

    It installs for the person who runs it, so it asks for no administrator rights; the entry in the Start menu
    and the one under "Installed apps" come and go with it.
    """
    with tempfile.TemporaryDirectory(prefix="easyfoam-installed-") as scratch:
        target = Path(scratch) / "EasyFOAM"
        quiet = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER"]
        done = subprocess.run([str(installer), *quiet, f"/DIR={target}", f"/LOG={Path(scratch) / 'install.log'}"],
                              timeout=1800)  # fmt: skip
        cli, uninstaller = target / "easyfoam-cli.exe", target / "unins000.exe"
        try:
            if done.returncode != 0 or not cli.is_file() or not (target / "EasyFOAM.exe").is_file():
                raise SystemExit(f"the installer did not install (exit code {done.returncode})")
            said = subprocess.run([str(cli), "--version"], capture_output=True, text=True, timeout=300)
            if said.returncode != 0 or version() not in said.stdout:
                raise SystemExit(f"the installed easyfoam-cli --version said: {said.stdout!r} {said.stderr!r}")
            check = subprocess.run([str(cli), "check-setup"], capture_output=True, text=True, timeout=300)
            if check.returncode not in (0, 1) or "OpenFOAM" not in check.stdout:  # 1: something is missing here
                raise SystemExit(f"the installed easyfoam-cli check-setup said: {check.stdout!r} {check.stderr!r}")
        finally:
            if uninstaller.is_file():
                subprocess.run([str(uninstaller), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], timeout=1800)
                for _ in range(120):  # the uninstaller hands over to a copy of itself and returns at once
                    if not target.exists():
                        break
                    time.sleep(0.5)
        if target.exists() and any(target.iterdir()):
            raise SystemExit(f"uninstalling left files behind: {[p.name for p in target.iterdir()][:8]}")
    print("[build] tried out: the installer installs, what it installed answers, and uninstalling takes it away")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the Windows program of EasyFOAM and its installer")
    parser.add_argument("--dist", type=Path, default=ROOT / "dist", help="where the results go (default: dist)")
    parser.add_argument("--work", type=Path, default=ROOT / "build", help="where the build works (default: build)")
    parser.add_argument("--no-installer", action="store_true", help="make the folder with the program only")
    parser.add_argument("--no-test", action="store_true", help="do not start what was built")
    parser.add_argument("--no-freeze", action="store_true", help="keep the folder built before; make the installer from it")
    parser.add_argument("--try-installer", action="store_true",
                        help="install into a scratch folder, start what was installed, and uninstall it")  # fmt: skip
    parser.add_argument("--print-version", action="store_true", help="print the version of the code and do nothing")
    args = parser.parse_args(argv)
    if args.print_version:
        print(version())
        return 0
    if sys.platform != "win32":
        raise SystemExit("the Windows program is built on Windows")
    made = args.work / "package"
    make_icon(made / "easyfoam.ico")
    (made / "version_info.txt").write_text(version_info(version()), encoding="utf-8")
    program = args.dist / "EasyFOAM"
    if not args.no_freeze:
        freeze(args.dist, args.work, made)
    elif not (program / "EasyFOAM.exe").is_file():
        raise SystemExit(f"{program} holds no program yet: build without --no-freeze first")
    count = collect_licences(program)
    size = sum(f.stat().st_size for f in program.rglob("*") if f.is_file())
    print(f"[build] {program}: EasyFOAM {version()}, {size / 1e6:.0f} MB, the licences of {count} libraries")
    if not args.no_test:
        try_out(program)
    if not args.no_installer:
        installer = make_installer(program, args.dist, made)
        if args.try_installer:
            try_installer(installer)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
