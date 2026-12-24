"""Launch a disposable offline AppContainer with no device capabilities."""

import ctypes as ct
import os
from ctypes import wintypes as w
from pathlib import Path
import shutil
import subprocess
import uuid
import time

ROOT = Path(__file__).resolve().parents[1]
P = ct.c_void_p
Z = ct.c_size_t
kernel = ct.WinDLL("kernel32", use_last_error=True)
userenv = ct.WinDLL("userenv", use_last_error=True)
adv = ct.WinDLL("advapi32", use_last_error=True)


class Caps(ct.Structure):
    _fields_ = [("sid", P), ("caps", P), ("count", w.DWORD), ("reserved", w.DWORD)]


class Startup(ct.Structure):
    _fields_ = [("size", w.DWORD), ("pad", ct.c_byte * 100), ("attributes", P)]


class Proc(ct.Structure):
    _fields_ = [("process", w.HANDLE), ("thread", w.HANDLE), ("pid", w.DWORD), ("tid", w.DWORD)]


class JobLimit(ct.Structure):
    _fields_ = [
        ("basic_times", ct.c_longlong * 2),
        ("flags", w.DWORD),
        ("minmax", Z * 2),
        ("active", w.DWORD),
        ("affinity", Z),
        ("priority", w.DWORD),
        ("scheduling", w.DWORD),
        ("io", ct.c_uint64 * 6),
        ("memory", Z),
        ("rest", Z * 3),
    ]


def ok(value):
    if not value:
        raise ct.WinError(ct.get_last_error())
    return value


def execute(stage, cancelled=lambda: False):
    if ct.sizeof(P) != 8:
        raise RuntimeError("This importer requires 64-bit Windows.")
    stage = stage.resolve()
    name = "vcimport." + uuid.uuid4().hex[:20]
    sid, sid_text = P(), ct.c_wchar_p()
    result = userenv.CreateAppContainerProfile(name, name, name, None, 0, ct.byref(sid))
    if result:
        raise OSError(f"Cannot create offline importer ({result:#x})")
    proc = Proc()
    job = None
    attributes = None
    try:
        ok(adv.ConvertSidToStringSidW(sid, ct.byref(sid_text)))
        shutil.copytree(ROOT / "assets" / "reader", stage / "runtime")
        shutil.copyfile(ROOT / "voicechanger" / "reader.py", stage / "read.py")
        # The grant lives only on this unique disposable staging directory.
        subprocess.run(
            ["icacls", str(stage), "/grant", f"*{sid_text.value}:(OI)(CI)M"],
            check=True,
            capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        caps = Caps(sid, None, 0, 0)
        size = Z()
        kernel.InitializeProcThreadAttributeList(None, 1, 0, ct.byref(size))
        buf = ct.create_string_buffer(size.value)
        ok(kernel.InitializeProcThreadAttributeList(buf, 1, 0, ct.byref(size)))
        attributes = buf
        ok(
            kernel.UpdateProcThreadAttribute(
                buf, 0, 0x20009, ct.byref(caps), ct.sizeof(caps), None, None
            )
        )
        startup = Startup(ct.sizeof(Startup))
        startup.attributes = ct.addressof(buf)
        kernel.CreateJobObjectW.restype = w.HANDLE
        job = w.HANDLE(ok(kernel.CreateJobObjectW(None, None)))
        limit = JobLimit()
        limit.flags, limit.memory, limit.active = 0x2108, 1024**3, 1
        ok(kernel.SetInformationJobObject(job, 9, ct.byref(limit), ct.sizeof(limit)))
        exe = str(stage / "runtime" / "python.exe")
        args = ct.create_unicode_buffer(f'"{exe}" -I -B read.py')
        flags = 0x80000 | 0x8000000 | 4 | 0x400
        safe_env = {
            key: os.environ[key]
            for key in ("SystemRoot", "SystemDrive", "WINDIR", "LOCALAPPDATA", "APPDATA", "USERPROFILE")
        }
        safe_env.update(TEMP=str(stage), TMP=str(stage))
        env = ct.create_unicode_buffer("".join(f"{k}={v}\0" for k, v in sorted(safe_env.items())))
        ok(
            kernel.CreateProcessW(
                exe, args, None, None, False, flags, env, str(stage), ct.byref(startup), ct.byref(proc)
            )
        )
        handle = w.HANDLE(proc.process)
        ok(kernel.AssignProcessToJobObject(job, handle))
        kernel.ResumeThread(w.HANDLE(proc.thread))
        deadline = time.monotonic() + 120
        while kernel.WaitForSingleObject(handle, 100) != 0:
            if cancelled():
                raise InterruptedError("Import cancelled")
            if time.monotonic() > deadline:
                raise TimeoutError("The import exceeded two minutes.")
        if not (stage / "result.json").exists():
            code = w.DWORD()
            kernel.GetExitCodeProcess(handle, ct.byref(code))
            raise RuntimeError(f"Importer stopped before validation ({code.value:#x})")
    finally:
        if proc.process:
            kernel.TerminateProcess(w.HANDLE(proc.process), 1)
            kernel.WaitForSingleObject(w.HANDLE(proc.process), 3000)
            kernel.CloseHandle(w.HANDLE(proc.process))
            kernel.CloseHandle(w.HANDLE(proc.thread))
        if job:
            kernel.CloseHandle(job)
        if attributes is not None:
            kernel.DeleteProcThreadAttributeList(attributes)
        kernel.LocalFree(sid_text)
        adv.FreeSid(sid)
        userenv.DeleteAppContainerProfile(name)
