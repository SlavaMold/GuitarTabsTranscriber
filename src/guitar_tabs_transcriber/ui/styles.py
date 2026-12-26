WORKSPACE_STYLE = """
QWidget#workspace {
    background: #121720;
    color: #e8edf5;
}
QFrame#section {
    background: #1a212c;
    border: 1px solid #35404f;
    border-radius: 10px;
}
QFrame#cameraCanvas, QScrollArea#tracksArea, QWidget#tracksContent {
    background: #10151d;
    border: 1px solid #303c4c;
    border-radius: 6px;
}
QWidget#tracksContent {
    border: 0;
}
QFrame#trackRow {
    background: #202a38;
    border: 1px solid #35475d;
    border-radius: 6px;
}
QLabel#trackTitle {
    color: #edf2f9;
    font-weight: 650;
}
QLabel#trackLevel {
    color: #c2cedd;
    font-size: 11px;
}
QLabel#trackClip {
    min-height: 30px;
    padding: 3px 7px;
    background: #152233;
    border-radius: 4px;
    border: 1px solid #40516a;
}
QProgressBar#trackMeter {
    background: #0e141d;
    border: 1px solid #425269;
    border-radius: 3px;
}
QProgressBar#trackMeter::chunk {
    background: #52cc92;
}
QProgressBar#trackMeter[clipping="true"]::chunk {
    background: #fa6375;
}
QLabel#sectionTitle {
    color: #edf2f9;
    font-size: 16px;
    font-weight: 650;
}
QLabel#cameraTitle {
    color: #c2cedd;
    font-weight: 600;
}
QLabel#recordingStatus {
    color: #b6c5d7;
}
QPushButton {
    color: #edf3fb;
    background: #293647;
    border: 1px solid #46566c;
    border-radius: 6px;
    padding: 8px 14px;
    font-weight: 600;
}
QPushButton#videoButton, QPushButton#sessionButton {
    background: #27516b;
    border-color: #477590;
}
QPushButton:hover, QPushButton#videoButton:hover, QPushButton#sessionButton:hover {
    background: #36546e;
}
QPushButton:focus {
    border-color: #a4ccf1;
}
QPushButton[recording="true"], QPushButton#videoButton[recording="true"],
QPushButton#sessionButton[recording="true"] {
    background: #61333e;
    border-color: #ab6471;
}
QPushButton:disabled, QPushButton#videoButton:disabled, QPushButton#sessionButton:disabled {
    color: #a1aebe;
    background: #242d39;
    border-color: #384456;
}
QFrame#trackRow QPushButton {
    padding: 5px 8px;
}
QPushButton#addTrackButton {
    padding: 3px 12px;
}
"""
