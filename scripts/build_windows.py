"""Build the standalone Windows application with uv run --group build."""

import subprocess
import sys
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory

from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo,
    StringFileInfo,
    StringStruct,
    StringTable,
    VarFileInfo,
    VarStruct,
    VSVersionInfo,
)

from guitar_tabs_transcriber.ui import APP_NAME, ICON_PATH

ROOT = Path(__file__).resolve().parents[1]
EXE_NAME = f"{APP_NAME}.exe"


def windows_version_info(version: str) -> VSVersionInfo:
    parts = tuple(int(part) for part in version.split("."))
    if len(parts) > 4 or any(not 0 <= part <= 65535 for part in parts):
        raise ValueError("Windows needs up to four version numbers between 0 and 65535.")
    revision = parts + (0,) * (4 - len(parts))
    fields = {
        "CompanyName": "SlavaMold",
        "FileDescription": "Guitar audio and video recording and editing",
        "FileVersion": version,
        "InternalName": "GuitarTabsTranscriber",
        "OriginalFilename": EXE_NAME,
        "ProductName": APP_NAME,
        "ProductVersion": version,
    }
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=revision, prodvers=revision, OS=0x40004, fileType=0x1),
        kids=[
            StringFileInfo([StringTable("040904B0", [StringStruct(key, value) for key, value in fields.items()])]),
            VarFileInfo([VarStruct("Translation", [0x0409, 1200])]),
        ],
    )


def main() -> None:
    if sys.platform != "win32":
        raise SystemExit("Run the Windows build on Windows.")

    with (ROOT / "pyproject.toml").open("rb") as config:
        version = tomllib.load(config)["project"]["version"]
    resources = windows_version_info(version)
    output = ROOT / "dist"
    output.mkdir(exist_ok=True)
    destination = output / EXE_NAME
    metronome_sounds = ROOT / "src/guitar_tabs_transcriber/assets/metronome"
    with TemporaryDirectory(prefix="gtt-build-", dir=output) as directory:
        build_dir = Path(directory)
        version_file = build_dir / "version.txt"
        version_file.write_text(str(resources), encoding="utf-8")
        subprocess.run(
            [
                sys.executable, "-m", "PyInstaller",
                "--name", APP_NAME, "--onefile", "--windowed", "--noupx",
                "--icon", str(ICON_PATH), "--version-file", str(version_file),
                "--add-data", f"{ICON_PATH}:guitar_tabs_transcriber/ui",
                "--add-data", f"{metronome_sounds}:guitar_tabs_transcriber/assets/metronome",
                "--distpath", str(build_dir), "--specpath", str(build_dir),
                "--workpath", str(build_dir / "work"),
                str(ICON_PATH.with_name("__main__.py")),
            ],
            cwd=ROOT,
            check=True,
        )
        try:
            (build_dir / EXE_NAME).replace(destination)
        except PermissionError as error:
            raise SystemExit(f"Close the existing application and rerun the build: {destination}") from error
    print(f"Built {APP_NAME} {version}\n{destination}")


if __name__ == "__main__":
    main()
