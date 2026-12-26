import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from .main_window import MainWindow


def main() -> int:
    app = QApplication(sys.argv)
    window = MainWindow(Path.cwd() / "export" / "vaw")
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
