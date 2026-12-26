import logging
import sys
from argparse import ArgumentParser
from pathlib import Path

from PySide6.QtCore import QElapsedTimer, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtWidgets import QApplication, QSplashScreen

from guitar_tabs_transcriber.ui import APP_NAME, ICON_PATH
from guitar_tabs_transcriber.ui.styles import ACCENT, EDITOR, PANEL, TEXT
from guitar_tabs_transcriber.ui.windows_scene import register_scene_files


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    frozen = getattr(sys, "frozen", False)
    executable = Path(sys.executable)
    workspace = executable.parent if frozen else Path.cwd()
    parser = ArgumentParser(prog=executable.name if frozen else "python -m guitar_tabs_transcriber.ui")
    parser.add_argument("scene", nargs="?", type=Path)
    parser.add_argument("--workspace", default=workspace, type=Path)
    arguments = parser.parse_args(app.arguments()[1:])
    workspace = arguments.workspace.resolve()

    icon = QIcon(str(ICON_PATH))
    app.setWindowIcon(icon)
    screen = QSplashScreen(icon.pixmap(192, 192), Qt.WindowType.WindowStaysOnTopHint)
    elapsed = QElapsedTimer()
    elapsed.start()
    screen.show()
    app.processEvents()

    from guitar_tabs_transcriber.ui.main_window import MainWindow

    app.styleHints().setColorScheme(Qt.ColorScheme.Dark)
    palette = app.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor(PANEL))
    palette.setColor(QPalette.ColorRole.Base, QColor(EDITOR))
    palette.setColor(QPalette.ColorRole.Text, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(ACCENT))
    app.setPalette(palette)
    window = MainWindow(workspace / "export" / "vaw")
    try:
        register_scene_files(workspace)
    except OSError:
        logging.exception("Could not register scene files with Windows")
    if arguments.scene is not None:
        window.open_scene_file(arguments.scene.resolve())

    def show_window() -> None:
        window.show()
        screen.finish(window)

    QTimer.singleShot(max(0, 600 - elapsed.elapsed()), show_window)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
