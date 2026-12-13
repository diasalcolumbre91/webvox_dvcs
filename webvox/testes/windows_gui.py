"""Apoio de testes para encontrar e comandar somente janelas do processo em teste."""

import ctypes
from ctypes import wintypes
import struct
import time


USER = ctypes.WinDLL("user32", use_last_error=True)
CALLBACK = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
USER.EnumWindows.argtypes = (CALLBACK, wintypes.LPARAM)
USER.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
USER.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
USER.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
USER.MapVirtualKeyW.argtypes = (wintypes.UINT, wintypes.UINT)
USER.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
USER.PostMessageA.argtypes = USER.PostMessageW.argtypes


def windows(pid):
    result = []

    @CALLBACK
    def collect(hwnd, _):
        owner = wintypes.DWORD()
        USER.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid:
            title = ctypes.create_unicode_buffer(260)
            name = ctypes.create_unicode_buffer(260)
            USER.GetWindowTextW(hwnd, title, len(title))
            USER.GetClassNameW(hwnd, name, len(name))
            result.append((hwnd, title.value, name.value))
        return True

    USER.EnumWindows(collect, 0)
    return result


def wait_for(probe, timeout=12):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = probe()
        if result:
            return result
        time.sleep(0.06)
    raise TimeoutError(f"Tempo de espera excedido: {probe.__name__}")


def press(hwnd, vk):
    return press_timed(hwnd, vk)[0]


def press_timed(hwnd, vk):
    scan = USER.MapVirtualKeyW(vk, 0)
    extended = 1 << 24 if vk in {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28} else 0
    data = 1 | (scan << 16) | extended
    sent = time.monotonic()
    if not USER.PostMessageW(hwnd, 0x100, vk, data):
        raise ctypes.WinError(ctypes.get_last_error())
    posted = time.monotonic()
    USER.PostMessageW(hwnd, 0x101, vk, data | 0xC0000000)
    return sent, posted


def type_text(hwnd, value):
    for letter in value:
        if not USER.PostMessageW(hwnd, 0x102, ord(letter), 1):
            raise ctypes.WinError(ctypes.get_last_error())
        # O buffer do DVCRT comporta 64 caracteres. Simule digitação gradual.
        time.sleep(0.024)


def send_extended_key(hwnd, code):
    # Envie um código do DVCRT sem alterar o teclado do usuário.
    for byte in (0, code):
        if not USER.PostMessageA(hwnd, 0x102, byte, 1):
            raise ctypes.WinError(ctypes.get_last_error())


def go_to_page_start(hwnd):
    send_extended_key(hwnd, 0x84)  # Ctrl+Page Up


def capture_bmp(hwnd, destination):
    gdi = ctypes.WinDLL("gdi32", use_last_error=True)
    USER.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
    USER.GetDC.argtypes = (wintypes.HWND,)
    USER.GetDC.restype = wintypes.HDC
    USER.ReleaseDC.argtypes = (wintypes.HWND, wintypes.HDC)
    USER.PrintWindow.argtypes = (wintypes.HWND, wintypes.HDC, wintypes.UINT)
    gdi.CreateCompatibleDC.argtypes = (wintypes.HDC,)
    gdi.CreateCompatibleDC.restype = wintypes.HDC
    gdi.CreateCompatibleBitmap.argtypes = (wintypes.HDC, ctypes.c_int, ctypes.c_int)
    gdi.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi.SelectObject.argtypes = (wintypes.HDC, wintypes.HGDIOBJ)
    gdi.SelectObject.restype = wintypes.HGDIOBJ
    gdi.GetDIBits.argtypes = (wintypes.HDC, wintypes.HBITMAP, wintypes.UINT,
                             wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT)
    gdi.DeleteObject.argtypes = (wintypes.HGDIOBJ,)
    gdi.DeleteDC.argtypes = (wintypes.HDC,)
    rect = wintypes.RECT()
    if not USER.GetWindowRect(hwnd, ctypes.byref(rect)):
        raise ctypes.WinError(ctypes.get_last_error())
    width, height = rect.right - rect.left, rect.bottom - rect.top
    display = USER.GetDC(hwnd)
    memory = gdi.CreateCompatibleDC(display)
    bitmap = gdi.CreateCompatibleBitmap(display, width, height)
    previous = gdi.SelectObject(memory, bitmap)
    try:
        if not USER.PrintWindow(hwnd, memory, 0):
            raise ctypes.WinError(ctypes.get_last_error())
        gdi.SelectObject(memory, previous)
        pixels = ctypes.create_string_buffer(width * height * 4)
        info = ctypes.create_string_buffer(struct.pack("<IiiHHIIiiII", 40, width, height,
                                                       1, 32, 0, len(pixels), 0, 0, 0, 0))
        if not gdi.GetDIBits(memory, bitmap, 0, height, pixels, info, 0):
            raise ctypes.WinError(ctypes.get_last_error())
        header = struct.pack("<2sIHHI", b"BM", 54 + len(pixels), 0, 0, 54)
        destination.write_bytes(header + info.raw[:40] + pixels.raw)
    finally:
        gdi.DeleteObject(bitmap)
        gdi.DeleteDC(memory)
        USER.ReleaseDC(hwnd, display)
