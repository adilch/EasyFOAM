"""Small things the application remembers between sessions: recent projects, the layout, folded sections."""

from __future__ import annotations

import json
import os
from pathlib import Path

from easyfoam.model import PROJECT_FILE
from easyfoam.storage import write_text_safely

MAX_RECENT = 8
MAX_RANGES = 30  # projects whose colour ranges are remembered


def state_file() -> Path:
    override = os.environ.get("EASYFOAM_STATE_FILE")
    return Path(override) if override else Path.home() / ".easyfoam" / "state.json"


def _read() -> dict:
    try:
        data = json.loads(state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(data: dict) -> None:
    try:
        write_text_safely(state_file(), json.dumps(data, indent=2))
    except OSError:
        pass  # remembering is a convenience; never fail because of it


def load_recent() -> list[str]:
    """Recently opened project folders that still exist, newest first."""
    return [p for p in _read().get("recent", []) if (Path(p) / PROJECT_FILE).is_file()]


def add_recent(folder: os.PathLike | str) -> list[str]:
    folder = str(Path(folder).resolve())
    data = _read()
    others = [p for p in data.get("recent", []) if os.path.normcase(p) != os.path.normcase(folder)]
    data["recent"] = [folder, *others][:MAX_RECENT]
    _write(data)
    return load_recent()


def projects_folder() -> Path:
    """Where new projects are created by default."""
    saved = _read().get("projects_folder")
    return Path(saved) if saved else Path.home() / "Documents" / "EasyFOAM"


def remember_projects_folder(folder: os.PathLike | str) -> None:
    data = _read()
    data["projects_folder"] = str(folder)
    _write(data)


def load_layout() -> dict:
    """How the panels of the main window were arranged last time (empty if never saved)."""
    layout = _read().get("layout")
    return layout if isinstance(layout, dict) else {}


def save_layout(layout: dict) -> None:
    data = _read()
    data["layout"] = layout
    _write(data)


def load_sections() -> dict[str, bool]:
    """Which sections of the forms were left folded (True) or open (False), by name."""
    sections = _read().get("sections")
    return {k: v for k, v in sections.items() if isinstance(v, bool)} if isinstance(sections, dict) else {}


def save_section(key: str, folded: bool) -> None:
    data = _read()
    sections = data.get("sections") if isinstance(data.get("sections"), dict) else {}
    sections[key] = folded
    data["sections"] = sections
    _write(data)


def load_colour_map() -> str:
    """The colour map the results were last shown in ("" if never chosen)."""
    name = _read().get("colour_map")
    return name if isinstance(name, str) else ""


def save_colour_map(name: str) -> None:
    data = _read()
    data["colour_map"] = name
    _write(data)


def load_ranges(folder: os.PathLike | str) -> dict[str, tuple[float, float]]:
    """The colour ranges fixed for the results of a project, by field."""
    ranges = _read().get("ranges")
    mine = ranges.get(os.path.normcase(str(Path(folder).resolve()))) if isinstance(ranges, dict) else None
    if not isinstance(mine, dict):
        return {}
    pairs = {k: v for k, v in mine.items() if isinstance(v, list) and len(v) == 2}
    return {k: (float(v[0]), float(v[1])) for k, v in pairs.items() if all(isinstance(x, (int, float)) for x in v)}


def save_ranges(folder: os.PathLike | str, ranges: dict[str, tuple[float, float]]) -> None:
    """Keep the colour ranges of a project; those of the projects used longest ago are forgotten."""
    data = _read()
    kept = data.get("ranges") if isinstance(data.get("ranges"), dict) else {}
    key = os.path.normcase(str(Path(folder).resolve()))
    kept.pop(key, None)
    if ranges:
        kept[key] = {field: list(pair) for field, pair in ranges.items()}
    data["ranges"] = dict(list(kept.items())[-MAX_RANGES:])
    _write(data)


def load_appearance() -> tuple[str, float]:
    """The theme (light, dark or system) and the text size in points chosen last time."""
    data = _read()
    theme = data.get("theme") if data.get("theme") in ("light", "dark", "system") else "light"
    size = data.get("text_size")
    return theme, float(size) if isinstance(size, (int, float)) and 6 <= size <= 20 else 9.5


def load_setup_check_at_start() -> bool:
    """Whether the set-up check shows itself at the start for as long as OpenFOAM is missing (it does at first)."""
    return _read().get("setup_check_at_start") is not False


def save_setup_check_at_start(show: bool) -> None:
    data = _read()
    data["setup_check_at_start"] = bool(show)
    _write(data)


def save_appearance(theme: str, text_size: float) -> None:
    data = _read()
    data["theme"], data["text_size"] = theme, text_size
    _write(data)
