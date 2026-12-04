import os
import sys

try:
    from PySide6 import QtWidgets
except ImportError:
    from PySide2 import QtWidgets

from src.ui_config import AppConfig
from src.ui_main import ModAnalyzer


BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def main():
    app = QtWidgets.QApplication(sys.argv)
    config = AppConfig(BASE_DIR)
    window = ModAnalyzer(config)
    window.show()
    exec_fn = getattr(app, "exec", None) or app.exec_
    sys.exit(exec_fn())


if __name__ == "__main__":
    main()
