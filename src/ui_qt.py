from __future__ import annotations

"""Centralized Qt.py loader and Qt5/Qt6 enum/API compatibility helpers."""

try:
    from Qt import QtCore, QtGui, QtWidgets, __binding__, __binding_version__
except ImportError:
    try:
        from src.lib.Qt import QtCore, QtGui, QtWidgets, __binding__, __binding_version__
    except ImportError as exc:
        raise ImportError(
            "Qt.py is required. Install it with 'pip install Qt.py' "
            "or place Qt.py inside 'src/lib/Qt.py'."
        ) from exc

# Works with both Qt.py 2.x (QtGui.QAction) and Qt.py 1.x (QtWidgets.QAction)
QAction = getattr(QtGui, "QAction", None) or QtWidgets.QAction


def qt_enum(owner, group_name: str, member_name: str):
    """Resolve scoped Qt6 enums (PyQt6/PySide6) with automatic fallback to flat Qt5 enums."""
    group = getattr(owner, group_name, None)
    if group is not None and hasattr(group, member_name):
        return getattr(group, member_name)
    return getattr(owner, member_name)


def exec_app(app) -> int:
    """Run the QApplication event loop across Qt5 (exec_) and Qt6 (exec)."""
    exec_fn = getattr(app, "exec", None) or app.exec_
    return exec_fn()

def exec_obj(obj, *args):
    """Run exec()/exec_() on QDialog or QMenu across Qt5 and Qt6."""
    exec_fn = getattr(obj, "exec", None) or obj.exec_
    return exec_fn(*args)
