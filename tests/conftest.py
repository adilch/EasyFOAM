import os
import sys
import tempfile

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_API", "pyside6")
# never touch the real list of recent projects while testing
os.environ["EASYFOAM_STATE_FILE"] = os.path.join(tempfile.mkdtemp(prefix="easyfoam-test-"), "state.json")


@pytest.fixture(scope="session")
def qapp():
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    yield app


@pytest.fixture(autouse=True)
def _no_windows_left():
    """Closed windows are deleted after each test: every change of the theme goes through all widgets there are."""
    yield
    widgets = sys.modules.get("PySide6.QtWidgets")
    app = widgets.QApplication.instance() if widgets else None
    if app is None:
        return
    from PySide6.QtCore import QEvent

    for widget in app.topLevelWidgets():
        if isinstance(widget, widgets.QMainWindow) and widget.parent() is None and not widget.isVisible():
            widget.deleteLater()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
