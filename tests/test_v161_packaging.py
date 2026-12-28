"""0.16.1: the recipe of the Windows program and its installer, and the checks GitHub runs, hold together."""

import importlib.util
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

import easyfoam

ROOT = Path(__file__).resolve().parent.parent
PACKAGING = ROOT / "packaging"


@pytest.fixture(scope="module")
def build():
    """packaging/build.py as a module (the folder is not a package: "packaging" is the name of a library)."""
    spec = importlib.util.spec_from_file_location("easyfoam_build", PACKAGING / "build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_version_is_stated_once_and_read_everywhere(build):
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert build.version() == easyfoam.__version__ == project["version"]
    assert build.main(["--print-version"]) == 0


def test_windows_gets_the_version_as_four_numbers(build):
    assert build.version_numbers("0.16.1") == (0, 16, 1, 0)
    assert build.version_numbers("1.2") == (1, 2, 0, 0)
    assert build.version_numbers("2.0.0rc1") == (2, 0, 0, 1)
    info = build.version_info("0.16.1")
    assert "filevers=(0, 16, 1, 0)" in info and "StringStruct('ProductVersion', '0.16.1')" in info
    assert "StringStruct('ProductName', 'EasyFOAM')" in info


def test_the_logo_becomes_an_icon_in_every_size_windows_asks_for(build, tmp_path, qapp):
    image = pytest.importorskip("PIL.Image")
    target = tmp_path / "made" / "easyfoam.ico"
    build.make_icon(target)
    with image.open(target) as icon:
        assert icon.format == "ICO"
        assert {size[0] for size in icon.info["sizes"]} == set(build.ICON_SIZES)
        largest = icon.convert("RGBA")
    assert largest.size == (256, 256)
    assert largest.getpixel((128, 20))[:3] == (0x25, 0x63, 0xEB)  # the blue of the logo
    assert largest.getpixel((1, 1))[3] == 0  # its corners are round: nothing there


def test_the_licences_of_the_libraries_travel_with_the_program(build, tmp_path):
    count = build.collect_licences(tmp_path)
    listed = (tmp_path / "licenses" / "README.txt").read_text(encoding="utf-8")
    assert "GNU General Public License, version 3 or later" in listed and "github.com/adilch/EasyFOAM" in listed
    names = [line.split(" ")[0].lower() for line in listed.splitlines() if re.match(r"^\S+ \S+: ", line)]
    assert count == len(names) and "numpy" in names and "python" in names
    assert not {"pytest", "ruff", "pyinstaller", "easyfoam"} & set(names)  # tools, and the program itself
    assert any((tmp_path / "licenses").glob("numpy-*/LICENSE*"))
    assert all(len(line) < 130 for line in listed.splitlines())  # a name of the licence, not its whole text
    lgpl = (tmp_path / "licenses" / "LGPL-3.0.txt").read_text(encoding="utf-8")  # Qt names it without bringing it
    assert "GNU LESSER GENERAL PUBLIC LICENSE" in lgpl and "Version 3, 29 June 2007" in lgpl
    assert not list((tmp_path / "licenses").rglob("*Commercial*"))


def test_the_cad_reader_stays_on_its_gpl_line():
    """gmsh 5.0 changed its licence to the AGPL: it is not packed into the installer without a decision."""
    declared = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["optional-dependencies"]
    assert any(re.fullmatch(r"gmsh>=4\.\d+,<5", need) for need in declared["cad"])


def test_the_recipe_packs_what_the_program_reads_from_files():
    recipe = (PACKAGING / "easyfoam.spec").read_text(encoding="utf-8")
    for needed in ('"easyfoam" / "gui" / "icons"', '"docs" / "index.html"', '"docs" / "tutorials"', '"docs" / "assets"',
                   '"LICENSE"'):  # fmt: skip
        assert needed in recipe
    assert (ROOT / "easyfoam" / "gui" / "icons" / "easyfoam.svg").is_file()
    assert (ROOT / "docs" / "tutorials" / "index.json").is_file()  # what the "?" of each step looks its page up in
    assert 'program(window, "EasyFOAM", console=False)' in recipe
    assert 'program(commands, "easyfoam-cli", console=True)' in recipe
    for script in ("entry_gui.py", "entry_cli.py"):
        assert f'analysed("{script}")' in recipe and (PACKAGING / script).is_file()
    assert "upx=False" in recipe


def test_the_installer_replaces_an_older_version_and_needs_no_administrator():
    script = (PACKAGING / "easyfoam.iss").read_text(encoding="utf-8")
    assert "AppId={{1E611283-01F1-4070-A71F-5DBC35BBD2EE}" in script  # never to change: it is how versions find each other
    assert "PrivilegesRequired=lowest" in script and "DefaultDirName={autopf}\\EasyFOAM" in script
    assert 'Type: filesandordirs; Name: "{app}\\_internal"' in script
    assert "OutputBaseFilename=EasyFOAM-{#AppVersion}-setup" in script
    assert script.count("{app}\\EasyFOAM.exe") >= 4  # the Start menu, the desktop, the start at the end, the icon
    assert "#error AppVersion is not given" in script


def test_the_installer_is_found_where_inno_setup_puts_itself(build, tmp_path, monkeypatch):
    monkeypatch.setattr(build.shutil, "which", lambda name: None)
    for name in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        monkeypatch.setenv(name, str(tmp_path / name))
    assert build.find_inno_setup() is None
    compiler = tmp_path / "LOCALAPPDATA" / "Programs" / "Inno Setup 6" / "ISCC.exe"  # installed for one person
    compiler.parent.mkdir(parents=True)
    compiler.write_bytes(b"")
    assert build.find_inno_setup() == compiler
    monkeypatch.setattr(build.shutil, "which", lambda name: "C:/tools/ISCC.exe")
    assert build.find_inno_setup() == Path("C:/tools/ISCC.exe")


def test_github_runs_the_fast_tests_and_the_lint_at_every_push():
    tests = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
    assert re.search(r"^on:\n  push:\n  pull_request:\n", tests, re.M)
    assert "os: [windows-latest, ubuntu-latest]" in tests
    assert 'python -m pytest -m "not openfoam"' in tests  # the runs of the real OpenFOAM take hours
    assert "python -m ruff check easyfoam website tests packaging" in tests
    assert "contents: read" in tests and "contents: write" not in tests


@pytest.mark.parametrize("name", ["tests.yml", "installer.yml"])
def test_github_draws_the_3d_view_as_a_user_sees_it(name):
    """The display helper would switch PyVista to "off screen", which leaves the 3D view without its mouse."""
    workflow = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
    helper = workflow.split("pyvista/setup-headless-display-action@")[1].split("- name:")[0]
    assert "pyvista: false" in helper and "install-mesa3d-offscreen: false" in helper and "qt: true" in helper


def test_a_tag_builds_the_installer_and_only_a_tag_publishes_it():
    installer = (ROOT / ".github" / "workflows" / "installer.yml").read_text(encoding="utf-8")
    assert 'tags: ["v*"]' in installer and "workflow_dispatch:" in installer
    assert "python packaging/build.py --print-version" in installer  # the tag has to be the version of the code
    assert "python packaging/build.py --try-installer" in installer
    build_job, publish_job = installer.split("\n  publish:\n")
    assert "contents: write" not in build_job  # what builds cannot publish
    assert "if: startsWith(github.ref, 'refs/tags/v')" in publish_job and "contents: write" in publish_job
    assert "gh release create" in publish_job and "--verify-tag" in publish_job
    extras = re.search(r'pip install -e "\.\[([a-z,]+)\]"', build_job).group(1).split(",")
    declared = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["optional-dependencies"]
    assert set(extras) <= set(declared) and {"gui", "cad", "movie", "package"} <= set(extras)


def test_a_picture_that_fails_ends_the_program_with_an_error(tmp_path):
    """The build starts the window with --snapshot: it must end by itself, not wait for somebody to close it."""
    script = (
        "import sys\n"
        "from easyfoam.gui import app\n"
        "def fail(window, path):\n"
        "    raise RuntimeError('no picture today')\n"
        "app.save_snapshot = fail\n"
        "sys.exit(app.main(['--snapshot', sys.argv[1], '--delay', '200']))\n"
    )
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "EASYFOAM_STATE_FILE": str(tmp_path / "state.json")}
    done = subprocess.run([sys.executable, "-c", script, str(tmp_path / "window.png")], cwd=ROOT, env=env, timeout=120,
                          capture_output=True)  # fmt: skip
    assert done.returncode == 1, done.stderr.decode(errors="replace")
    assert "The picture of the window could not be saved" in (tmp_path / "easyfoam.log").read_text(encoding="utf-8")
