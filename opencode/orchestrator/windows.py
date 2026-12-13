"""Windows process primitives for the orchestrator sidecar.

Only the standard library: ctypes against kernel32. Everything degrades to a
documented no-op/False on non-Windows so the package still imports, but the
real behaviour is Windows-only by design (no flock, /proc, killpg or setsid).
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import time
from ctypes import wintypes

IS_WINDOWS = os.name == "nt"

# creation flags for a detached sidecar child: no inherited console, own group
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
PROCESS_SET_QUOTA = 0x0100
PROCESS_TERMINATE = 0x0001
SYNCHRONIZE = 0x00100000

ERROR_ALREADY_EXISTS = 183
ERROR_FILE_NOT_FOUND = 2
ERROR_PATH_NOT_FOUND = 3

WAIT_OBJECT_0 = 0
WAIT_TIMEOUT = 258

JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9


class AlreadyRunning(RuntimeError):
    """Raised when the named single-instance mutex is already held."""


class _IO_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_ulonglong),
        ("WriteOperationCount", ctypes.c_ulonglong),
        ("OtherOperationCount", ctypes.c_ulonglong),
        ("ReadTransferCount", ctypes.c_ulonglong),
        ("WriteTransferCount", ctypes.c_ulonglong),
        ("OtherTransferCount", ctypes.c_ulonglong),
    ]


class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", wintypes.LARGE_INTEGER),
        ("PerJobUserTimeLimit", wintypes.LARGE_INTEGER),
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


_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True) if IS_WINDOWS else None


def _bind() -> None:
    """Declare argtypes/restypes so 64-bit handles are never truncated."""
    k = _kernel32
    k.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    k.CreateMutexW.restype = wintypes.HANDLE
    k.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    k.OpenMutexW.restype = wintypes.HANDLE
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    k.CloseHandle.restype = wintypes.BOOL
    k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    k.CreateJobObjectW.restype = wintypes.HANDLE
    k.SetInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    k.SetInformationJobObject.restype = wintypes.BOOL
    k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    k.AssignProcessToJobObject.restype = wintypes.BOOL
    k.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k.TerminateJobObject.restype = wintypes.BOOL
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.OpenProcess.restype = wintypes.HANDLE
    k.GetProcessTimes.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
    ]
    k.GetProcessTimes.restype = wintypes.BOOL
    k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k.WaitForSingleObject.restype = wintypes.DWORD


if IS_WINDOWS:
    _bind()


def detach_creation_flags() -> int:
    """Creation flags for a detached sidecar child (no console, own group)."""
    return DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP if IS_WINDOWS else 0


# -- single instance ---------------------------------------------------------


def create_mutex(name: str) -> tuple[int, bool]:
    """Create/open a named mutex. Returns (handle, already_existed)."""
    if not IS_WINDOWS:
        raise OSError("named mutexes require Windows")
    # CreateMutexW only sets last error on the "already exists" path; clear it
    # so a stale 183 from an earlier call cannot misreport this one
    ctypes.set_last_error(0)
    handle = _kernel32.CreateMutexW(None, False, name)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    return handle, ctypes.get_last_error() == ERROR_ALREADY_EXISTS


def open_mutex(name: str) -> int | None:
    """Open an existing named mutex, or return None when it does not exist."""
    if not IS_WINDOWS:
        raise OSError("named mutexes require Windows")
    handle = _kernel32.OpenMutexW(SYNCHRONIZE, False, name)
    if handle:
        return handle
    err = ctypes.get_last_error()
    if err in (ERROR_FILE_NOT_FOUND, ERROR_PATH_NOT_FOUND):
        return None
    raise ctypes.WinError(err)


def is_mutex_running(name: str) -> bool:
    handle = open_mutex(name)
    if handle is None:
        return False
    close_handle(handle)
    return True


def acquire_singleton(name: str) -> int:
    """Create the mutex or raise AlreadyRunning; caller keeps the handle."""
    handle, existed = create_mutex(name)
    if existed:
        close_handle(handle)
        raise AlreadyRunning(name)
    return handle


def open_singleton(name: str) -> int:
    """Join an existing singleton (a parent may hold it) or create it."""
    handle = open_mutex(name)
    if handle is not None:
        return handle
    return acquire_singleton(name)


def close_handle(handle: int | None) -> None:
    if handle and IS_WINDOWS:
        _kernel32.CloseHandle(handle)


# -- process identity --------------------------------------------------------


def process_identity(pid: int) -> tuple[int, int] | None:
    """(pid, creation_time) for a live process, or None if it is gone."""
    if not IS_WINDOWS or not pid:
        return None
    handle = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return None
    try:
        created = wintypes.FILETIME()
        exited = wintypes.FILETIME()
        kernel = wintypes.FILETIME()
        user = wintypes.FILETIME()
        if not _kernel32.GetProcessTimes(
            handle,
            ctypes.byref(created),
            ctypes.byref(exited),
            ctypes.byref(kernel),
            ctypes.byref(user),
        ):
            return None
        creation = (created.dwHighDateTime << 32) | created.dwLowDateTime
        return int(pid), creation
    finally:
        _kernel32.CloseHandle(handle)


def is_pid_alive(pid: int) -> bool:
    """True only while the process exists and has not exited (no pid reuse)."""
    if not IS_WINDOWS or not pid:
        return False
    handle = _kernel32.OpenProcess(
        SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid)
    )
    if not handle:
        return False
    try:
        return _kernel32.WaitForSingleObject(handle, 0) == WAIT_TIMEOUT
    finally:
        _kernel32.CloseHandle(handle)


# -- job objects -------------------------------------------------------------


def create_job(kill_on_close: bool = True) -> int:
    """Create an anonymous job object; KILL_ON_JOB_CLOSE kills the tree."""
    if not IS_WINDOWS:
        raise OSError("job objects require Windows")
    handle = _kernel32.CreateJobObjectW(None, None)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    if kill_on_close:
        info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        ok = _kernel32.SetInformationJobObject(
            handle,
            JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
            ctypes.byref(info),
            ctypes.sizeof(info),
        )
        if not ok:
            err = ctypes.get_last_error()
            close_handle(handle)
            raise ctypes.WinError(err)
    return handle


def assign_process(job: int, pid: int) -> None:
    """Put a process (and its future children) into the job."""
    if not IS_WINDOWS:
        raise OSError("job objects require Windows")
    handle = _kernel32.OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, False, int(pid))
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not _kernel32.AssignProcessToJobObject(job, handle):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        _kernel32.CloseHandle(handle)


def terminate_job(job: int, exit_code: int = 1) -> None:
    if not IS_WINDOWS:
        raise OSError("job objects require Windows")
    if not _kernel32.TerminateJobObject(job, exit_code):
        raise ctypes.WinError(ctypes.get_last_error())


# -- termination -------------------------------------------------------------


def terminate_tree_with_grace(pid: int, grace_s: float = 30.0) -> bool:
    """Wait grace_s for a graceful exit, then kill the process tree.

    The caller is expected to have asked nicely first (/stop endpoint plus
    control file). Returns True when the process is gone afterwards.
    """
    deadline = time.monotonic() + max(0.0, grace_s)
    while time.monotonic() < deadline:
        if not is_pid_alive(pid):
            return True
        time.sleep(0.05)
    if not is_pid_alive(pid):
        return True
    subprocess.run(
        ["taskkill", "/PID", str(pid), "/T", "/F"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=CREATE_NO_WINDOW if IS_WINDOWS else 0,
        check=False,
    )
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        if not is_pid_alive(pid):
            return True
        time.sleep(0.05)
    return not is_pid_alive(pid)
