# Workbench colors from the installed VS Code Dark 2026 theme.
EDITOR = "#121314"
PANEL = "#191a1b"
DIVIDER = "#2a2b2c"
TEXT = "#bbbebf"
MUTED = "#858889"
ACCENT = "#3994bc"


WORKSPACE_STYLE = """
QWidget#workspace {
    background: #121314;
    color: #bbbebf;
}
QFrame#section, QWidget#trackHeaders {
    background: #191a1b;
    border: 1px solid #2a2b2c;
}
QFrame#cameraCanvas, QScrollArea#tracksArea, QWidget#tracksContent {
    background: #121314;
    border: 1px solid #2a2b2c;
}
QWidget#tracksContent {
    border: 0;
}
QFrame#trackRow {
    background: #202122;
    border-bottom: 1px solid #2a2b2c;
}
QLabel#trackTitle, QLabel#cameraTitle {
    color: #bbbebf;
    font-weight: 600;
}
QLabel#trackLevel, QLabel#recordingStatus {
    color: #a0a2a3;
    font-size: 11px;
}
QLabel#timelineTime {
    color: #a5d6ff;
    padding: 3px 7px;
    font-family: Consolas, monospace;
    background: #121314;
}
QProgressBar#trackMeter {
    background: #121314;
    border: 1px solid #333536;
    border-radius: 2px;
}
QProgressBar#trackMeter::chunk {
    background: #72c892;
}
QProgressBar#trackMeter[clipping="true"]::chunk {
    background: #f28772;
}
QLabel#sectionTitle {
    color: #bbbebf;
    font-size: 15px;
    font-weight: 650;
}
QPushButton, QToolButton {
    color: #bbbebf;
    background: #242526;
    border: 1px solid #333536;
    border-radius: 4px;
    padding: 7px 12px;
}
QPushButton#sessionButton {
    color: #ffffff;
    background: #297aa0;
    border-color: #297aa0;
}
QPushButton:hover, QToolButton:hover {
    background: #313233;
}
QPushButton#sessionButton:hover {
    background: #2b7da3;
}
QPushButton:focus, QToolButton:focus {
    border-color: #3994bc;
}
QPushButton[recording="true"], QPushButton#sessionButton[recording="true"] {
    color: #f7e2dc;
    background: #462725;
    border-color: #a85a50;
}
QPushButton:disabled, QPushButton#sessionButton:disabled, QToolButton:disabled {
    color: #777879;
    background: #202122;
    border-color: #2a2b2c;
}
QPushButton#addTrackButton, QPushButton#timelineButton, QPushButton#metronomeButton, QToolButton {
    padding: 3px 6px;
}
QPushButton#metronomeButton:checked {
    color: #dceeff;
    background: #194b66;
    border-color: #3994bc;
}
QToolButton::menu-indicator {
    image: none;
}
QMenu {
    background: #202122;
    color: #bfbfbf;
    border: 1px solid #2a2b2c;
}
QMenu::item:selected {
    background: #2e3a40;
}
QScrollBar:horizontal, QScrollBar:vertical {
    background: #191a1b;
    height: 11px;
    width: 11px;
    margin: 0;
}
QScrollBar::handle {
    background: #555759;
    min-width: 18px;
    min-height: 18px;
}
QScrollBar::handle:hover {
    background: #77797a;
}
QScrollBar::add-line, QScrollBar::sub-line {
    width: 0;
    height: 0;
}
QScrollBar::add-page, QScrollBar::sub-page {
    background: transparent;
}
"""
