"""Executa os ensaios DVCS em um desktop separado, sem capturar o teclado do usuário."""

from contextlib import contextmanager
import ctypes
from ctypes import wintypes as W
import os
import subprocess
from uuid import uuid4

from windows_gui import USER


KERNEL = ctypes.WinDLL("kernel32", use_last_error=True)


class StartupInfo(ctypes.Structure):
    _fields_ = [
        ("cb", W.DWORD), ("reserved", W.LPWSTR), ("desktop", W.LPWSTR), ("title", W.LPWSTR),
        *[(name, W.DWORD) for name in ("x", "y", "width", "height", "columns", "rows", "attributes", "flags")],
        ("show", W.WORD), ("extra_size", W.WORD), ("extra", W.LPVOID),
        ("stdin", W.HANDLE), ("stdout", W.HANDLE), ("stderr", W.HANDLE),
    ]


class ProcessInfo(ctypes.Structure):
    _fields_ = [("process", W.HANDLE), ("thread", W.HANDLE), ("pid", W.DWORD), ("tid", W.DWORD)]


class ProcessEntry(ctypes.Structure):
    _fields_ = [
        ("size", W.DWORD), ("usage", W.DWORD), ("pid", W.DWORD), ("heap", ctypes.c_size_t),
        ("module", W.DWORD), ("threads", W.DWORD), ("parent", W.DWORD), ("priority", W.LONG),
        ("flags", W.DWORD), ("exe", W.WCHAR * 260),
    ]


def bind(library, name, result, *arguments):
    function = getattr(library, name)
    function.restype = result
    function.argtypes = arguments
    return function


create_desktop = bind(USER, "CreateDesktopW", W.HANDLE, W.LPCWSTR, W.LPCWSTR, W.LPVOID, W.DWORD, W.DWORD, W.LPVOID)
set_desktop = bind(USER, "SetThreadDesktop", W.BOOL, W.HANDLE)
get_desktop = bind(USER, "GetThreadDesktop", W.HANDLE, W.DWORD)
close_desktop = bind(USER, "CloseDesktop", W.BOOL, W.HANDLE)
thread_id = bind(KERNEL, "GetCurrentThreadId", W.DWORD)
close_handle = bind(KERNEL, "CloseHandle", W.BOOL, W.HANDLE)
create_process = bind(KERNEL, "CreateProcessW", W.BOOL, W.LPCWSTR, W.LPWSTR, W.LPVOID, W.LPVOID, W.BOOL,
                      W.DWORD, W.LPVOID, W.LPCWSTR, ctypes.POINTER(StartupInfo), ctypes.POINTER(ProcessInfo))
wait_process = bind(KERNEL, "WaitForSingleObject", W.DWORD, W.HANDLE, W.DWORD)
exit_code = bind(KERNEL, "GetExitCodeProcess", W.BOOL, W.HANDLE, ctypes.POINTER(W.DWORD))
terminate_process = bind(KERNEL, "TerminateProcess", W.BOOL, W.HANDLE, W.UINT)
snapshot = bind(KERNEL, "CreateToolhelp32Snapshot", W.HANDLE, W.DWORD, W.DWORD)
first_process = bind(KERNEL, "Process32FirstW", W.BOOL, W.HANDLE, ctypes.POINTER(ProcessEntry))
next_process = bind(KERNEL, "Process32NextW", W.BOOL, W.HANDLE, ctypes.POINTER(ProcessEntry))


@contextmanager
def isolated_desktop():
    name = "WebvoxTeste-" + uuid4().hex
    previous = get_desktop(thread_id())
    handle = create_desktop(name, None, None, 0, 0x000F01FF, None)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not set_desktop(handle):
            raise ctypes.WinError(ctypes.get_last_error())
        yield name
    finally:
        set_desktop(previous)
        close_desktop(handle)


class DesktopProcess:
    def __init__(self, desktop, command, cwd, env=None):
        args = list(map(str, command))
        line = ctypes.create_unicode_buffer(subprocess.list2cmdline(args))
        startup = StartupInfo(cb=ctypes.sizeof(StartupInfo), desktop=desktop)
        info = ProcessInfo()
        variables = os.environ if env is None else env
        environ = ctypes.create_unicode_buffer("\0".join(f"{key}={variables[key]}"
                                                         for key in sorted(variables, key=str.casefold)) + "\0\0")
        if not create_process(args[0], line, None, None, False, 0x08000400, environ,
                              str(cwd), ctypes.byref(startup), ctypes.byref(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        self.pid = info.pid
        self.handle = info.process
        close_handle(info.thread)

    def wait(self, timeout):
        result = wait_process(self.handle, round(timeout * 1000))
        if result == 258:
            raise TimeoutError("O processo do ensaio ainda está ativo.")
        if result != 0:
            raise ctypes.WinError(ctypes.get_last_error())
        code = W.DWORD()
        if not exit_code(self.handle, ctypes.byref(code)):
            raise ctypes.WinError(ctypes.get_last_error())
        return code.value

    def close(self):
        if wait_process(self.handle, 0) == 258:
            subprocess.run(["taskkill.exe", "/PID", str(self.pid), "/T", "/F"], capture_output=True,
                           creationflags=subprocess.CREATE_NO_WINDOW, timeout=10, check=False)
            if wait_process(self.handle, 0) == 258:
                terminate_process(self.handle, 1)
            wait_process(self.handle, 5000)
        close_handle(self.handle)


def direct_children(pid):
    handle = snapshot(2, 0)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        entry = ProcessEntry(size=ctypes.sizeof(ProcessEntry))
        exists = first_process(handle, ctypes.byref(entry))
        while exists:
            if entry.parent == pid:
                yield entry.pid
            exists = next_process(handle, ctypes.byref(entry))
    finally:
        close_handle(handle)
