"""Tie only the model processes we start to this desktop session on Windows."""
import ctypes as ct
from ctypes import wintypes as win
import os
import subprocess


class _Limits(ct.Structure):
    _fields_ = [
        ("process_time", ct.c_int64), ("job_time", ct.c_int64),
        ("flags", win.DWORD), ("min_ws", ct.c_size_t), ("max_ws", ct.c_size_t),
        ("active", win.DWORD), ("affinity", ct.c_size_t), ("priority", win.DWORD),
        ("scheduling", win.DWORD),
    ]


class _ExtendedLimits(ct.Structure):
    _fields_ = [
        ("basic", _Limits), ("io", ct.c_uint64 * 6),
        ("memory", ct.c_size_t * 4),
    ]


def guard_process(proc):
    """Use a private non-inherited job. Never look up a process by name or PID.

    Restrictive parent jobs can prevent nested assignment. The normal shutdown
    path below still closes our original Popen handle in that case.
    """
    handle = getattr(proc, "_handle", None)
    if os.name != "nt" or not isinstance(handle, int):
        return None
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateJobObjectW
    create.argtypes, create.restype = (ct.c_void_p, win.LPCWSTR), win.HANDLE
    limits = kernel.SetInformationJobObject
    limits.argtypes = (win.HANDLE, ct.c_int, ct.c_void_p, win.DWORD)
    assign = kernel.AssignProcessToJobObject
    assign.argtypes = (win.HANDLE, win.HANDLE)
    close = kernel.CloseHandle
    close.argtypes = (win.HANDLE,)
    job = create(None, None)
    if not job:
        return None
    info = _ExtendedLimits()
    info.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if limits(job, 9, ct.byref(info), ct.sizeof(info)) and assign(job, handle):
        return lambda: close(job)
    close(job)
    return None


def stop_process(proc, release):
    try:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
    finally:
        if release:
            release()
