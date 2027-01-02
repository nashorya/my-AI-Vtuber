"""CI 专用：在真的 Windows 桌面上双击 exe，确认控制台能打开，并截图。不填账号，不点任何按钮。"""

import ctypes
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

from PIL import ImageGrab

exe, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2])
user = ctypes.windll.user32
user.FindWindowW.restype = wintypes.HWND
user.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, *[ctypes.c_int] * 4, wintypes.UINT]
user.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
child = subprocess.Popen([str(exe)])
window = None
for _ in range(120):
    window = user.FindWindowW("TkTopLevel", "小双直播间")
    if window or child.poll() is not None:
        break
    time.sleep(0.5)
assert window, f"控制台没有打开，退出码 {child.poll()}"
user.SetWindowPos(window, wintypes.HWND(-1), 10, 10, 0, 0, 0x0041)
time.sleep(4)
box = wintypes.RECT()
user.GetWindowRect(window, ctypes.byref(box))
ImageGrab.grab((box.left, box.top, box.right, box.bottom)).save(out)
print("窗口大小", box.right - box.left, box.bottom - box.top)
user.PostMessageW(window, 0x0010, 0, 0)
assert child.wait(30) == 0, "关窗后没有正常退出"
print("打开和关闭都正常")
