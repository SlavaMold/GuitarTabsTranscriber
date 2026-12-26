import ctypes
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager

os.environ["SD_ENABLE_ASIO"] = "1"

import sounddevice as sd


@contextmanager
def asio_driver_thread() -> Iterator[None]:
    """Initialize Windows COM on the thread that opens and closes ASIO."""
    if sys.platform != "win32":
        yield
        return

    ole32 = ctypes.OleDLL("ole32")
    ole32.CoUninitialize.restype = None
    ole32.CoInitialize(None)
    try:
        yield
    finally:
        ole32.CoUninitialize()

