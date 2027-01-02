"""CI 专用：在真的 Windows 桌面上双击 exe，确认控制台能打开，并截图。不填账号，不点任何按钮。"""

import ctypes
import subprocess
import sys
import tempfile
import time
import zipfile
from ctypes import wintypes
from pathlib import Path

from PIL import ImageGrab

exe, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2])
user = ctypes.windll.user32
user.FindWindowW.restype = wintypes.HWND
user.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, *[ctypes.c_int] * 4, wintypes.UINT]
user.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]


def explain():
    """没打开时，把桌面、窗口列表和控制台自己的报错都留下来。"""
    ImageGrab.grab().save(out)
    kind = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def text(window, call):
        buffer = ctypes.create_unicode_buffer(512)
        call(wintypes.HWND(window), buffer, 512)
        return buffer.value

    def show(window, _):
        if user.IsWindowVisible(wintypes.HWND(window)):
            print("窗口", text(window, user.GetClassNameW), "|", text(window, user.GetWindowTextW))
        return True

    def part(window, _):
        print("    ", text(window, user.GetWindowTextW))
        return True

    user.EnumWindows(kind(show), 0)
    box = user.FindWindowW("#32770", None)
    if box:
        user.EnumChildWindows(wintypes.HWND(box), kind(part), 0)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        zipfile.ZipFile(exe.parent.parent / "Night.zip").extractall(tmp)
        try:
            run = subprocess.run(
                [sys.executable, "-I", "-X", "utf8", str(Path(tmp) / "desk.py")],
                capture_output=True, text=True, encoding="utf8", timeout=15,
            )
            print("直接运行退出码", run.returncode, run.stdout[-3000:], run.stderr[-3000:])
        except subprocess.TimeoutExpired as e:
            print("直接运行能保持打开", e.stderr)


child = subprocess.Popen([str(exe)])
window = None
for _ in range(60):
    window = user.FindWindowW("TkTopLevel", "小双直播间")
    if window or child.poll() is not None:
        break
    time.sleep(0.5)
if not window:
    explain()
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
