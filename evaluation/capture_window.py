"""通过 Windows PrintWindow 截取可见 Chrome 窗口，保留地址栏及系统缩放。"""
import ctypes
from ctypes import wintypes as win
import sys
import time
from PIL import Image


def capture(title, destination):
    user = ctypes.windll.user32
    gdi = ctypes.windll.gdi32
    user.SetProcessDPIAware()
    windows = []

    @ctypes.WINFUNCTYPE(win.BOOL, win.HWND, win.LPARAM)
    def find_window(hwnd, _):
        name, kind = ctypes.create_unicode_buffer(512), ctypes.create_unicode_buffer(100)
        user.GetWindowTextW(hwnd, name, len(name))
        user.GetClassNameW(hwnd, kind, len(kind))
        if user.IsWindowVisible(hwnd) and kind.value == "Chrome_WidgetWin_1" and title in name.value:
            windows.append(hwnd)
        return True

    user.EnumWindows(find_window, 0)
    hwnd = windows[0]
    user.SetWindowPos(hwnd, 0, 40, 40, 1540, 1150, 0x14)
    time.sleep(.55)
    rect = win.RECT()
    user.GetWindowRect(hwnd, ctypes.byref(rect))
    width, height = rect.right - rect.left, rect.bottom - rect.top
    screen = user.GetDC(hwnd)
    dc = gdi.CreateCompatibleDC(screen)
    bitmap = gdi.CreateCompatibleBitmap(screen, width, height)
    previous = gdi.SelectObject(dc, bitmap)
    try:
        # PW_RENDERFULLCONTENT 让 Chrome 将合成后的窗口画到位图中。
        if not user.PrintWindow(hwnd, dc, 2):
            raise OSError("Windows 窗口截图失败")
        gdi.SelectObject(dc, previous)
        header = ctypes.create_string_buffer(40)
        import struct
        struct.pack_into("<IiiHH", header, 0, 40, width, -height, 1, 32)
        pixels = ctypes.create_string_buffer(width * height * 4)
        if gdi.GetDIBits(dc, bitmap, 0, height, pixels, header, 0) != height:
            raise OSError("窗口位图读取失败")
        Image.frombytes("RGB", (width, height), pixels.raw, "raw", "BGRX").save(destination)
    finally:
        gdi.SelectObject(dc, previous)
        gdi.DeleteObject(bitmap)
        gdi.DeleteDC(dc)
        user.ReleaseDC(hwnd, screen)


if __name__ == "__main__":
    capture(sys.argv[1], sys.argv[2])
