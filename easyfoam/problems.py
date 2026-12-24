"""What went wrong inside EasyFOAM, written down so that it can be repaired.

- ``start`` opens the log file: one line for each thing EasyFOAM does, and the whole story of each unexpected error.
- ``report`` turns an error into a text for an issue on GitHub, where anyone can read it. Everything in the log and in
  a report has therefore been through ``public``, which takes out names of people, computers and folders.
- ``Sentinel`` recognises a session that ended in a hard crash (inside a graphics driver, say), where Python gets no
  chance to report anything: the next session finds what was left behind.

Nothing is ever sent from here. Failed OpenFOAM runs are another matter: see ``easyfoam.failures``.
"""

from __future__ import annotations

import contextlib
import faulthandler
import getpass
import logging
import os
import platform
import re
import socket
import sys
import traceback
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from urllib.parse import urlencode

from easyfoam import __version__
from easyfoam.storage import lock_file, unlock_file

NEW_ISSUE = "https://github.com/adilch/EasyFOAM/issues/new"
LOG_FILE = "easyfoam.log"
LOG_SIZE = 1_000_000  # bytes: a longer log is put aside when EasyFOAM starts, and the one before it goes
LOG_LINES_IN_REPORT = 20
PACKAGES = ("PySide6-Essentials", "pyvista", "vtk", "pyqtgraph", "numpy")

_DATED = re.compile(r"\d{4}-\d\d-\d\d ")  # a line of the log that says what happened, not where in the code

log = logging.getLogger("easyfoam")
log.addHandler(logging.NullHandler())  # nothing on the console when EasyFOAM is used as a library


# --- taking out what is private -----------------------------------------------------------------------------------

_hidden: dict[str, str] = {}  # folder -> what stands for it
_FOLDERS = re.compile(
    r"""(?<![\w.>])(?:[A-Za-z]:[\\/]+|\\\\+(?=\w)|/+(?=(?:home|Users|mnt|media|root|srv|data|tmp|var)/))"""
    r"""(?:[^\\/:*?"'<>|\r\n]*[^\\/:*?"'<>|\s][\\/]+)*"""  # a name may hold spaces but does not end in one
)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def hide(folder: os.PathLike | str, name: str) -> None:
    """Write ``name`` for this folder from now on (the project that is open, for example)."""
    for known in [known for known, shown in _hidden.items() if shown == name]:
        del _hidden[known]
    _hidden[str(folder)] = name
    drive = re.match(r"([A-Za-z]):[\\/]+(.*)", str(folder))
    if drive:  # the same folder as OpenFOAM in WSL sees it
        _hidden[f"/mnt/{drive[1].lower()}/{drive[2]}"] = name


def _as_pattern(folder: str) -> re.Pattern | None:
    """Matches a folder however it is written: with either slash, or with the doubled ones of a Python string."""
    parts = [re.escape(part) for part in re.split(r"[\\/]+", folder) if part]
    if not parts:
        return None
    start = r"[\\/]+" if folder[0] in "\\/" else ""
    return re.compile(start + r"[\\/]+".join(parts) + r"(?=[\\/\s\"':;,.)\]]|$)", re.IGNORECASE if os.name == "nt" else 0)


def _code_folders() -> list[str]:
    """Where programs live: their own folders say nothing about the user, and what follows says where an error was."""
    here = Path(__file__).resolve().parent.parent
    return sorted({str(here), *(p for p in sys.path if p and Path(p).is_dir())}, key=len, reverse=True)


def _names() -> dict[str, str]:
    """The names of the person and the computer, with what stands for them."""
    found = {}
    for read, shown in ((socket.gethostname, "<computer>"), (getpass.getuser, "<user>"),
                        (lambda: Path.home().name, "<user>")):  # fmt: skip
        with contextlib.suppress(Exception):  # a computer without a name has none to hide
            name = read()
            if len(name) > 2:
                found[name] = shown
    return found


def public(text: str) -> str:
    """The text without names of people, computers and folders, and without e-mail addresses."""
    for folder, shown in sorted(_hidden.items(), key=lambda item: -len(item[0])):
        pattern = _as_pattern(folder)
        if pattern is not None:
            text = pattern.sub(lambda _m, shown=shown: shown, text)
    for folder in _code_folders():
        pattern = _as_pattern(folder)
        if pattern is not None:
            text = re.sub(pattern.pattern + r"[\\/]+", "", text, flags=pattern.flags)
    text = _FOLDERS.sub("…/", text)  # any other folder: only the name of the file in it is left
    text = _EMAIL.sub("<e-mail>", text)
    for name, shown in _names().items():
        text = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", shown, text, flags=re.IGNORECASE)
    return text


# --- the log file -------------------------------------------------------------------------------------------------


class _Public(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return public(super().format(record))


class _Quiet(logging.FileHandler):
    """A log that cannot be written (a full disk) must not become a problem of its own."""

    def handleError(self, record: logging.LogRecord) -> None:
        pass


def start(folder: Path) -> Path | None:
    """Write the log in this folder from now on. Returns the file, or ``None`` if there can be none."""
    stop()
    path = Path(folder) / LOG_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_file() and path.stat().st_size > LOG_SIZE:
            with contextlib.suppress(OSError):  # another window may be writing to it
                os.replace(path, path.with_name(f"{path.stem}-before{path.suffix}"))
        handler = _Quiet(path, encoding="utf-8")
    except OSError:
        return None
    handler.setFormatter(_Public("%(asctime)s  %(levelname)-7s  %(message)s", "%Y-%m-%d %H:%M:%S"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.propagate = False
    return path


def stop() -> None:
    for handler in [h for h in log.handlers if isinstance(h, _Quiet)]:
        log.removeHandler(handler)
        handler.close()


def log_path() -> Path | None:
    """The log being written, if there is one."""
    return next((Path(h.baseFilename) for h in log.handlers if isinstance(h, _Quiet)), None)


def last_lines(count: int = LOG_LINES_IN_REPORT) -> list[str]:
    path = log_path()
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines() if path else []
    except OSError:
        return []
    return lines[-count:]


# --- errors and reports -------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Problem:
    """An error that nothing in the program expected."""

    title: str  # one line: what kind of error, and where
    trace: str
    where: str = ""  # tells this error from others, however often it comes

    @classmethod
    def from_error(cls, error: BaseException) -> Problem:
        trace = public("".join(traceback.format_exception(error)).rstrip())
        frames = traceback.extract_tb(error.__traceback__)
        own = [f for f in frames if "easyfoam" in Path(f.filename).parts or "easyfoam" in f.filename.replace("\\", "/")]
        last = (own or frames or [None])[-1]
        place = f" ({Path(last.filename).name}, {last.name})" if last else ""
        line = f":{last.lineno}" if last else ""
        name = type(error).__name__
        first = (str(error).strip().splitlines() or [""])[0]
        return cls(public(f"{name}: {first}"[:160].rstrip(": ") + place), trace, f"{name}{place}{line}")


def versions() -> str:
    """The program and what it runs on, in one line."""
    parts = [f"EasyFOAM {__version__}", platform.platform(), f"Python {platform.python_version()}"]
    for package in PACKAGES:
        with contextlib.suppress(metadata.PackageNotFoundError):
            parts.append(f"{package} {metadata.version(package)}")
    return ", ".join(parts)


def report(problem: Problem | None, about: str = "") -> str:
    """The text for an issue on GitHub. ``about`` says what kind of project was open."""
    parts = ["**What I did just before:** ", "", versions()]
    if about:
        parts.append(about)
    if problem is not None:
        parts += ["", "```", problem.trace, "```"]
    lines = [line for line in last_lines(5 * LOG_LINES_IN_REPORT) if _DATED.match(line)][-LOG_LINES_IN_REPORT:]
    if lines:
        parts += ["", "Last lines of the log:", "", "```", *lines, "```"]
    return public("\n".join(parts)) + "\n"


def issue_link(title: str = "") -> str:
    """The page on GitHub where a report is pasted. The report itself is not in the link: nothing leaves the computer
    until the user pastes it there and sends it."""
    body = "Paste the report from EasyFOAM here (Ctrl+V), and say what you did just before it went wrong.\n"
    return f"{NEW_ISSUE}?{urlencode({'title': public(title), 'body': body} if title else {'body': body})}"


# --- hard crashes -------------------------------------------------------------------------------------------------

#: "exceptions" that Windows raises and settles by itself while windows talk to each other: not crashes
_HARMLESS = re.compile(r"Windows fatal exception: code 0x800[17]", re.IGNORECASE)


def _crash_in(text: str) -> str:
    """The part of what ``faulthandler`` wrote that tells of a real crash, or ""."""
    blocks = re.split(r"(?m)^(?=Windows fatal exception|Fatal Python error)", text)
    return "".join(b for b in blocks if b.strip() and not _HARMLESS.match(b)).strip()


class Sentinel:
    """Stands by while EasyFOAM runs: a crash writes its last words into this session's file, which a normal end
    removes. The system holds a lock on the file for as long as the program runs."""

    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder)
        self._handle = None

    def left_behind(self) -> Problem | None:
        """The crash of an earlier session, once."""
        found = ""
        for path in sorted(self.folder.glob("crash-*.txt")):
            try:
                with path.open("a+", encoding="utf-8", errors="replace") as handle:
                    if not lock_file(handle):
                        continue  # that window is still open
                    handle.seek(0)
                    text = handle.read()
                    unlock_file(handle)
                path.unlink()
            except OSError:
                continue
            found = _crash_in(text) or found
        if not found:
            return None
        first = found.splitlines()[0].strip()
        return Problem(public(f"Crash: {first}"), public(found), "crash")

    def stand_by(self) -> bool:
        path = self.folder / f"crash-{os.getpid()}.txt"
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            handle = path.open("a+", encoding="utf-8")
            handle.truncate(0)
            lock_file(handle)
            handle.seek(0)
            faulthandler.enable(file=handle, all_threads=True)
        except (OSError, ValueError, RuntimeError):
            return False
        self._handle = handle
        return True

    def stand_down(self) -> None:
        handle, self._handle = self._handle, None
        if handle is None:
            return
        faulthandler.disable()
        with contextlib.suppress(OSError, ValueError):
            unlock_file(handle)
        handle.close()
        with contextlib.suppress(OSError):
            Path(handle.name).unlink()
