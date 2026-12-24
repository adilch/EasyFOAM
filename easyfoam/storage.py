"""Keeping a project's file safe: written whole or not at all, its earlier versions kept, one writer at a time.

- ``write_text_safely`` writes beside the file and swaps the new one in, so that a power cut or a full disk leaves
  the file as it was, never half of it.
- ``keep_version`` puts the file aside in ``<case>/.easyfoam/versions`` before it is replaced: the last few, and one
  about every ten minutes before those.
- ``CaseLock`` marks a project as open. The operating system holds the lock and lets go of it when the program ends,
  however it ends, so a crash leaves nothing to clear up.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import errno
import json
import os
import shutil
import socket
import time
from dataclasses import dataclass
from pathlib import Path

from easyfoam.model import PROJECT_FILE

VERSIONS = Path(".easyfoam") / "versions"
LOCK_FILE = Path(".easyfoam") / "open.lock"
LAST_KEPT = 5  # versions kept however close together they are ...
SPACING = dt.timedelta(minutes=10)  # ... and before those, one about this often
MOST_KEPT = 30
STAMP = "%Y%m%d-%H%M%S-%f"
SWAP_TRIES = 8  # a virus scanner or a sync program may hold the file for a moment


# --- writing ------------------------------------------------------------------------------------------------------


def write_text_safely(path: Path, text: str) -> None:
    """Replace a file as a whole: after a power cut or on a full disk it still holds what it held before."""
    path = Path(os.path.realpath(path))  # a link keeps pointing at the file it points at
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not os.access(path, os.W_OK):  # swapping would get round the protection on some systems
        raise PermissionError(errno.EACCES, "the file is write-protected", str(path))
    beside = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        with beside.open("w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            try:
                os.fsync(handle.fileno())  # on the disk itself before it takes the place of the old file
            except OSError as exc:
                if exc.errno not in (errno.EINVAL, errno.ENOTSUP):  # some network drives cannot do this
                    raise
        if path.exists():
            shutil.copymode(path, beside)
        for attempt in range(SWAP_TRIES):
            try:
                os.replace(beside, path)
                break
            except PermissionError:
                if attempt == SWAP_TRIES - 1:
                    raise
                time.sleep(0.03 * (attempt + 1))
    finally:
        with contextlib.suppress(OSError):
            beside.unlink(missing_ok=True)


# --- earlier versions ---------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Version:
    path: Path
    when: dt.datetime  # when it was put aside: it was the project until then

    def data(self) -> dict | None:
        """What it holds, or None if it cannot be read."""
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None


def versions(case_dir: Path) -> list[Version]:
    """The earlier versions kept of a project, newest first."""
    found = []
    with contextlib.suppress(OSError):
        for path in (Path(case_dir) / VERSIONS).glob("*.json"):
            with contextlib.suppress(ValueError):  # not one of ours, or a damaged file put aside
                found.append(Version(path, dt.datetime.strptime(path.stem, STAMP)))
    return sorted(found, key=lambda v: v.when, reverse=True)


def _surplus(kept: list[Version]) -> list[Version]:
    """The versions no longer needed, of a list with the newest first."""
    older = kept[LAST_KEPT:]
    spare, last = [], None
    for version in reversed(older):  # from the oldest on, so that one stays every so often
        if last is not None and version.when - last < SPACING:
            spare.append(version)
        else:
            last = version.when
    left = [v for v in kept if v not in spare]
    return spare + left[MOST_KEPT:]


def keep_version(case_dir: Path) -> None:
    """Put the project file aside before it is replaced. This is a safety net: it never stands in the way of a save."""
    source, folder = Path(case_dir) / PROJECT_FILE, Path(case_dir) / VERSIONS
    with contextlib.suppress(OSError):
        folder.mkdir(parents=True, exist_ok=True)
        when = dt.datetime.now()
        while (target := folder / f"{when.strftime(STAMP)}.json").exists():
            when += dt.timedelta(microseconds=1)
        shutil.copyfile(source, target)
        for version in _surplus(versions(case_dir)):
            version.path.unlink(missing_ok=True)


def restore(case_dir: Path, version: Version) -> None:
    """Make an earlier version the project again. What the file held until now is kept, even if it is damaged."""
    text = version.path.read_text(encoding="utf-8")
    path = Path(case_dir) / PROJECT_FILE
    if path.is_file():
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            with contextlib.suppress(OSError):
                damaged = f"damaged-{dt.datetime.now().strftime(STAMP)}.json"
                shutil.copyfile(path, Path(case_dir) / VERSIONS / damaged)
        else:
            keep_version(case_dir)
    write_text_safely(path, text)


# --- one writer at a time -----------------------------------------------------------------------------------------


class InUse(Exception):
    """The project is open somewhere else; ``where`` says where and since when, as far as is known."""

    def __init__(self, where: str = "") -> None:
        super().__init__("the project is open in another EasyFOAM" + (f" ({where})" if where else ""))
        self.where = where


_LOCKED_BYTE = 1 << 30  # far beyond the text in the file, which others can then still read


class CaseLock:
    """Marks a project as open for as long as it is held (or until the program ends)."""

    def __init__(self, case_dir: Path) -> None:
        self.case_dir = Path(case_dir)
        self._handle = None

    @property
    def held(self) -> bool:
        return self._handle is not None

    def take(self) -> bool:
        """Take the lock. Raises ``InUse`` if the project is open elsewhere; False where no lock can be made (a
        write-protected folder, some network drives), which must not keep anyone from opening the project."""
        if self.held:
            return True
        path = self.case_dir / LOCK_FILE
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            handle = path.open("a+", encoding="utf-8")
        except OSError:
            return False
        try:
            free = lock_file(handle)
        except OSError:
            handle.close()
            return False
        if not free:
            handle.seek(0)
            where = handle.read(200).strip()
            handle.close()
            raise InUse(where)
        self._handle = handle
        with contextlib.suppress(OSError):  # who has it is a courtesy to the others
            handle.seek(0)
            handle.truncate()
            handle.write(f"on {socket.gethostname()}, since {dt.datetime.now().strftime('%d %b %H:%M')}")
            handle.flush()
        return True

    def release(self) -> None:
        handle, self._handle = self._handle, None
        if handle is None:
            return
        with contextlib.suppress(OSError, ValueError):
            handle.seek(0)
            handle.truncate()  # the empty file stays: removing it could take a lock away from the next one
            handle.flush()
            unlock_file(handle)
        with contextlib.suppress(OSError):
            handle.close()


if os.name == "nt":
    import msvcrt

    def lock_file(handle) -> bool:
        """Lock the file for this program; False if another one has it."""
        os.lseek(handle.fileno(), _LOCKED_BYTE, os.SEEK_SET)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EDEADLK):
                return False
            raise
        return True

    def unlock_file(handle) -> None:
        os.lseek(handle.fileno(), _LOCKED_BYTE, os.SEEK_SET)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def lock_file(handle) -> bool:
        """Lock the file for this program; False if another one has it."""
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        return True

    def unlock_file(handle) -> None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
