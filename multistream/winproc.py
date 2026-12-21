"""Child-process helpers.

* Hide console windows for ffmpeg on Windows.
* Put every child in a Windows Job Object with KILL_ON_JOB_CLOSE, so ffmpeg
  processes can never outlive the app (even if it crashes or is killed from
  Task Manager) and keep holding the RTMP port.
* Locate the bundled ffmpeg executable.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path

log = logging.getLogger("multistream")

IS_WINDOWS = sys.platform == "win32"
CREATE_NO_WINDOW = 0x08000000

_job_handle = None

if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class _IO_COUNTERS(ctypes.Structure):
        _fields_ = [(n, ctypes.c_ulonglong) for n in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_longlong),
            ("PerJobUserTimeLimit", ctypes.c_longlong),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
            ("IoInfo", _IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    _JobObjectExtendedLimitInformation = 9
    _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000

    _k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    _k32.CreateJobObjectW.restype = wintypes.HANDLE
    _k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    _k32.SetInformationJobObject.restype = wintypes.BOOL
    _k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _k32.AssignProcessToJobObject.restype = wintypes.BOOL

    def _get_job():
        global _job_handle
        if _job_handle is None:
            h = _k32.CreateJobObjectW(None, None)
            if not h:
                raise OSError(ctypes.get_last_error(), "CreateJobObject failed")
            info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not _k32.SetInformationJobObject(h, _JobObjectExtendedLimitInformation,
                                                ctypes.byref(info), ctypes.sizeof(info)):
                raise OSError(ctypes.get_last_error(), "SetInformationJobObject failed")
            _job_handle = h
        return _job_handle


def attach_to_job(proc: subprocess.Popen) -> bool:
    """Make sure `proc` dies with this app. Returns True on success."""
    if not IS_WINDOWS:
        return True
    try:
        job = _get_job()
        handle = int(proc._handle)  # type: ignore[attr-defined]
        if not _k32.AssignProcessToJobObject(job, handle):
            raise OSError(ctypes.get_last_error(), "AssignProcessToJobObject failed")
        return True
    except Exception as exc:  # pragma: no cover - best effort
        log.warning("Could not attach ffmpeg to job object: %s", exc)
        return False


def popen(args: list[str], **kwargs) -> subprocess.Popen:
    """subprocess.Popen with no console window and app-lifetime binding."""
    if IS_WINDOWS:
        kwargs["creationflags"] = kwargs.get("creationflags", 0) | CREATE_NO_WINDOW
    else:
        kwargs.setdefault("start_new_session", True)
    proc = subprocess.Popen(args, **kwargs)
    attach_to_job(proc)
    return proc


def resource_dir() -> Path:
    """Folder holding bundled resources (PyInstaller-aware)."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def find_ffmpeg(override: str = "") -> str | None:
    exe = "ffmpeg.exe" if IS_WINDOWS else "ffmpeg"
    candidates: list[Path] = []
    if override:
        candidates.append(Path(override))
    env = os.environ.get("MULTISTREAM_FFMPEG")
    if env:
        candidates.append(Path(env))
    res = resource_dir()
    candidates += [res / "ffmpeg" / exe, res / exe]
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).parent / exe)
    for c in candidates:
        if c.is_file():
            return str(c)
    found = shutil.which("ffmpeg")
    return found
