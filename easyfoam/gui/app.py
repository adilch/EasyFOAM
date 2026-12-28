"""Start the EasyFOAM desktop application."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_API", "pyside6")


def grab_window(window):
    """A picture of the window (a ``QPixmap``), with the 3D view composited in.

    The 3D view is drawn by OpenGL, which a plain widget grab does not capture,
    so its image is rendered separately and painted into place.
    """
    from PySide6.QtCore import QPoint, QRect
    from PySide6.QtGui import QImage, QPainter

    pixmap = window.grab()
    viewer = window.viewer
    if viewer is not None and viewer.isVisible():
        image = viewer.screenshot()
        height, width = image.shape[:2]
        data = image[:, :, :3].copy().tobytes()
        frame = QImage(data, width, height, 3 * width, QImage.Format.Format_RGB888)
        target = QRect(viewer.plotter.mapTo(window, QPoint(0, 0)), viewer.plotter.size())
        painter = QPainter(pixmap)
        painter.drawImage(target, frame)
        painter.end()
    return pixmap


def save_snapshot(window, path: Path) -> None:
    """Save a picture of the window to a file."""
    grab_window(window).save(str(path))


def main(argv: list[str] | None = None) -> int:
    args = _arguments(argv)
    try:
        from easyfoam.gui import crash, state
    except ImportError as exc:  # no Qt, so no window to say it in
        from easyfoam.problems import NEW_ISSUE

        text = f"EasyFOAM cannot start: {exc}.\n\nInstall the parts it needs with:  pip install easyfoam[gui]"
        _say_without_qt(f"{text}\n\nIf that does not help, report it at {NEW_ISSUE}")
        return 1
    watch = crash.Watch(state.state_file().parent)
    crashed = watch.install()
    try:
        return _run(args, watch, crashed)
    except Exception as exc:  # before the window was there: nothing to carry on with
        from PySide6.QtWidgets import QApplication

        problem = crash.Problem.from_error(exc)
        crash.log.error("Could not start: %s\n%s", problem.title, problem.trace)
        if args.snapshot:  # started by a script: nobody is there to close a dialog
            return 1
        _app = QApplication.instance() or QApplication(sys.argv[:1])
        crash.ProblemDialog("EasyFOAM could not start", "This should not happen, whatever your computer is like. "
                            "The report below says where it went wrong.", problem, closing="Close").exec()  # fmt: skip
        return 1
    finally:
        watch.remove()


def _say_without_qt(text: str) -> None:
    if sys.stderr is not None:
        print(text, file=sys.stderr)
    if sys.platform == "win32" and sys.stderr is None:  # started from an icon: a console would not be seen
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, "EasyFOAM", 0x10)


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="easyfoam-gui", description="EasyFOAM desktop application")
    parser.add_argument("case", nargs="?", help="project folder to open")
    parser.add_argument("--step", help="workflow step to show (Geometry, Mesh, …)")
    parser.add_argument("--tab", help="bottom tab to show (Residuals, Forces, Log)")
    parser.add_argument("--field", help="result quantity to show")
    parser.add_argument("--mode", help="result display: slice, surface, water or mesh")
    parser.add_argument("--time", type=float, help="saved time to show (the nearest one is taken)")
    parser.add_argument("--snapshot", help="save a picture of the window to this file and quit")
    parser.add_argument("--delay", type=int, default=2500, help="milliseconds to wait before --snapshot")
    return parser.parse_args(sys.argv[1:] if argv is None else argv)


def _run(args: argparse.Namespace, watch, crashed) -> int:
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from easyfoam.gui.main_window import STEPS, MainWindow
    from easyfoam.model import PROJECT_FILE

    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("EasyFOAM")
    from easyfoam.gui import state, style

    style.choose(*state.load_appearance())  # the theme and text size of last time
    style.apply_style(app)
    window = MainWindow()
    window.watch, watch.window = watch, window
    if args.snapshot:
        window._offer_setup_check = False  # a picture of the window, not of a dialog over it
    window.show()
    if crashed is not None and not args.snapshot:
        watch.show_crash(crashed)
    if args.case:
        case = Path(args.case)
        if (case / PROJECT_FILE).is_file():
            window.open_project(case)
        else:
            window.statusBar().showMessage(f"{case} has no {PROJECT_FILE}")
    if args.step and args.step in STEPS:
        window.steps.setCurrentRow(STEPS.index(args.step))
    if args.time is not None:
        times = window.results_panel.time
        saved = [times.itemData(i) for i in range(times.count())]
        if saved:
            times.setCurrentIndex(min(range(len(saved)), key=lambda i: abs(saved[i] - args.time)))
    if args.field:
        window.results_panel.select_field(args.field, args.mode)
    if args.tab:
        for index in range(window.bottom.count()):
            if window.bottom.tabText(index) == args.tab:
                window.bottom.setCurrentIndex(index)
    failed: list[Exception] = []
    if args.snapshot:
        def snap() -> None:
            try:
                save_snapshot(window, Path(args.snapshot))
            except Exception as exc:  # no picture: say so and end, instead of staying open with nobody watching
                from easyfoam.gui import crash

                crash.log.error("The picture of the window could not be saved", exc_info=exc)
                failed.append(exc)
            finally:
                window.close()

        QTimer.singleShot(args.delay, snap)
    code = app.exec()
    return 1 if failed else code


if __name__ == "__main__":
    raise SystemExit(main())
