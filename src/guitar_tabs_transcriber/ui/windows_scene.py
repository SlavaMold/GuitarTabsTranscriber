import sys
from pathlib import Path
from subprocess import list2cmdline

from . import ICON_PATH

SCENE_PROG_ID = "GuitarToTabs.Scene"


def register_scene_files(workspace: Path) -> None:
    if sys.platform != "win32":
        return

    import ctypes
    import winreg

    from ..scene import SCENE_EXTENSION

    executable = Path(sys.executable)
    arguments = ["--workspace", str(workspace)]
    if getattr(sys, "frozen", False):
        icon_path = executable
    else:
        pythonw = executable.with_name("pythonw.exe")
        executable = pythonw if pythonw.is_file() else executable
        arguments[:0] = ["-m", "guitar_tabs_transcriber.ui"]
        icon_path = ICON_PATH
    command = list2cmdline([str(executable), *arguments]) + ' "%1"'
    changed = False

    def write_value(key_path: str, value: str, name: str = "") -> None:
        nonlocal changed
        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER, rf"Software\Classes\{key_path}", access=winreg.KEY_READ | winreg.KEY_WRITE,
        ) as key:
            try:
                if winreg.QueryValueEx(key, name) == (value, winreg.REG_SZ):
                    return
            except FileNotFoundError:
                pass
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
            changed = True

    write_value(SCENE_PROG_ID, "GuitarToTabs Scene")
    write_value(rf"{SCENE_PROG_ID}\DefaultIcon", f'"{icon_path}",0')
    write_value(rf"{SCENE_PROG_ID}\shell\open\command", command)
    write_value(rf"{SCENE_EXTENSION}\OpenWithProgids", "", SCENE_PROG_ID)
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, SCENE_EXTENSION) as key:
            current = winreg.QueryValueEx(key, "")[0]
    except FileNotFoundError:
        current = ""
    if not current:
        write_value(SCENE_EXTENSION, SCENE_PROG_ID)
    if changed:
        # SHCNE_ASSOCCHANGED with SHCNF_IDLIST refreshes Explorer's association cache.
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)
