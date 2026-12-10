import os
import sys

from src.ui_qt import QtWidgets, __binding__, __binding_version__, exec_app
from src.ui_config import AppConfig
from src.ui_main import ModAnalyzer


BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def main():
    print(f"Using {__binding__} {__binding_version__} via Qt.py")
    app = QtWidgets.QApplication(sys.argv)
    config = AppConfig(BASE_DIR)
    window = ModAnalyzer(config)
    window.show()
    sys.exit(exec_app(app))


if __name__ == "__main__":
    main()
