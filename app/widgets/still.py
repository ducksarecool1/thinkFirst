import ctypes
import os
from contextlib import contextmanager
from ctypes import wintypes
from dataclasses import dataclass

LAYERED, TOOL_WINDOW, NO_ACTIVATE, TOPMOST = 0x80000, 0x80, 0x8000000, 0x8
POPUP = 0x80000000
CATCH_CLICKS = 0x100  # Static windows pass clicks otherwise
SRCCOPY = 0xCC0020
OPAQUE = 4
ABOVE = 3
EX_STYLE = -20
PAINT_NOW = 0x100 | 0x80  # Update now, all children
SHOW_QUIETLY = 0x40 | 0x10 | 0x2 | 0x1  # Show, no focus, move or resize
CLICK_THROUGH = 0x20
SET_REDRAW = 0xB
REPAINT_ALL = 0x1 | 0x4 | 0x80  # Invalidate, erase, all children
SMOOTH = 4  # Averages pixels when shrinking

Box = tuple[float, float, float, float]  # x, y, width, height

if os.name == "nt":
    user = ctypes.WinDLL("user32")
    gdi = ctypes.WinDLL("gdi32")
    blend = ctypes.WinDLL("msimg32")
    dwm = ctypes.WinDLL("dwmapi")
    same_bytes = ctypes.CDLL("msvcrt").memcmp
    H, I = wintypes.HANDLE, ctypes.c_int
    P = ctypes.c_void_p
    # 64-bit handles need types
    for call, result, args in (
        (user.GetDC, H, (H,)),
        (user.ReleaseDC, I, (H, H)),
        (user.GetAncestor, H, (H, wintypes.UINT)),
        (user.GetWindow, H, (H, wintypes.UINT)),
        (user.GetWindowLongW, wintypes.LONG, (H, I)),
        (user.SetWindowLongW, wintypes.LONG, (H, I, wintypes.LONG)),
        (user.CreateWindowExW, H, (wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                   wintypes.DWORD, I, I, I, I, H, H, H, P)),
        (user.UpdateLayeredWindow, wintypes.BOOL, (H, H, P, P, H, P, wintypes.DWORD, P,
                                                   wintypes.DWORD)),
        (user.SetWindowPos, wintypes.BOOL, (H, H, I, I, I, I, wintypes.UINT)),
        (user.RedrawWindow, wintypes.BOOL, (H, P, H, wintypes.UINT)),
        (user.IsWindowVisible, wintypes.BOOL, (H,)),
        (user.SendMessageW, wintypes.LPARAM, (H, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)),
        (user.DestroyWindow, wintypes.BOOL, (H,)),
        (gdi.CreateCompatibleDC, H, (H,)),
        (gdi.CreateDIBSection, H, (H, P, wintypes.UINT, P, H, wintypes.DWORD)),
        (gdi.CreateSolidBrush, H, (wintypes.DWORD,)),
        (gdi.CreateRoundRectRgn, H, (I, I, I, I, I, I)),
        (gdi.SelectClipRgn, I, (H, H)),
        (gdi.SetStretchBltMode, I, (H, I)),
        (gdi.SetBrushOrgEx, wintypes.BOOL, (H, I, I, P)),
        (gdi.StretchBlt, wintypes.BOOL, (H, I, I, I, I, H, I, I, I, I, wintypes.DWORD)),
        (user.FillRect, I, (H, P, H)),
        (blend.AlphaBlend, wintypes.BOOL, (H, I, I, I, I, H, I, I, I, I, wintypes.DWORD)),
        (same_bytes, I, (P, P, ctypes.c_size_t)),
        (gdi.SelectObject, H, (H, H)),
        (gdi.BitBlt, wintypes.BOOL, (H, I, I, I, I, H, I, I, wintypes.DWORD)),
        (gdi.DeleteObject, wintypes.BOOL, (H,)),
        (gdi.DeleteDC, wintypes.BOOL, (H,)),
    ):
        call.restype, call.argtypes = result, args


class _LastInput(ctypes.Structure):
    _fields_ = [("size", wintypes.UINT), ("tick", wintypes.DWORD)]


# Time since any key or mouse input
def idle_ms() -> int:
    if os.name != "nt":
        return 1 << 30
    last = _LastInput(ctypes.sizeof(_LastInput), 0)
    user.GetLastInputInfo(ctypes.byref(last))
    return (ctypes.windll.kernel32.GetTickCount() - last.tick) & 0xFFFFFFFF


def _brush(color: str):
    red, green, blue = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return gdi.CreateSolidBrush(red | green << 8 | blue << 16)


def mix_colors(color_a: str, color_b: str, amount: float) -> str:
    amount = max(0.0, min(1.0, amount))
    a = [int(color_a[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(color_b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * amount):02x}" for x, y in zip(a, b))


def _between(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


# Windows skips repainting a widget while Tk moves its children
@contextmanager
def paused(widget):
    if os.name != "nt" or widget is None or not widget.winfo_viewable():
        yield
        return
    handle = widget.winfo_id()
    # Nested calls share the first pause
    if not user.IsWindowVisible(handle):
        yield
        return
    user.SendMessageW(handle, SET_REDRAW, 0, 0)
    try:
        yield
    finally:
        user.SendMessageW(handle, SET_REDRAW, 1, 0)
        user.RedrawWindow(handle, None, None, REPAINT_ALL)


# Off-screen picture with readable pixels
class _Sheet:
    def __init__(self, width: int, height: int) -> None:
        self.size = (width, height)
        self.dc = gdi.CreateCompatibleDC(None)
        header = (ctypes.c_int32 * 10)(40, width, -height, 1 | 32 << 16)
        self.pixels = ctypes.c_void_p()
        self.bitmap = gdi.CreateDIBSection(self.dc, header, 0, ctypes.byref(self.pixels), None, 0)
        self.before = gdi.SelectObject(self.dc, self.bitmap)
        gdi.SetStretchBltMode(self.dc, SMOOTH)
        gdi.SetBrushOrgEx(self.dc, 0, 0, None)

    def copy(self, source) -> bool:
        return bool(gdi.BitBlt(self.dc, 0, 0, *self.size, source, 0, 0, SRCCOPY))

    def fill(self, box: Box, color: str) -> None:
        x, y, w, h = map(round, box)
        brush = _brush(color)
        user.FillRect(self.dc, ctypes.byref(wintypes.RECT(x, y, x + w, y + h)), brush)
        gdi.DeleteObject(brush)

    # Fit width, keep the top, cut the rest
    def lay(self, box: Box, source: "_Sheet", part: Box, alpha: float) -> None:
        x, y, w, h = map(round, box)
        px, py, pw, ph = map(round, part)
        if min(w, h, pw, ph) < 1:
            return
        ratio = w / pw
        taken = min(ph, max(1, round(h / ratio)))
        spot = (x, y, w, max(1, min(h, round(taken * ratio))))
        if alpha >= 1:
            gdi.StretchBlt(self.dc, *spot, source.dc, px, py, pw, taken, SRCCOPY)
        elif alpha > 0:
            blend.AlphaBlend(self.dc, *spot, source.dc, px, py, pw, taken,
                             round(alpha * 255) << 16)

    def free(self) -> None:
        gdi.SelectObject(self.dc, self.before)
        gdi.DeleteObject(self.bitmap)
        gdi.DeleteDC(self.dc)


# One element turning into another
@dataclass
class Morph:
    start: Box
    end: Box
    start_color: str
    end_color: str
    start_page: str  # Colour behind each end
    end_page: str
    radius: float


# App's last frame, own window
class Still:
    def __init__(self, app) -> None:
        self.app = app
        self.window = None
        self.box = self._box()
        self.sheets: list[_Sheet] = []
        if os.name == "nt":
            self._show()

    def _box(self) -> tuple[int, int, int, int]:
        app = self.app
        return app.winfo_rootx(), app.winfo_rooty(), app.winfo_width(), app.winfo_height()

    def _sheet(self) -> _Sheet:
        self.sheets.append(_Sheet(*self.box[2:]))
        return self.sheets[-1]

    # Reads this window, never the screen
    def _read(self, sheet: _Sheet) -> bool:
        inner = self.app.winfo_id()
        source = user.GetDC(inner)
        try:
            return sheet.copy(source)
        finally:
            user.ReleaseDC(inner, source)

    def _show(self) -> None:
        x, y, w, h = self.box
        frame = user.GetAncestor(self.app.winfo_id(), 2)
        self.old = self._sheet()
        if not self._read(self.old):
            return
        self.window = user.CreateWindowExW(
            LAYERED | TOOL_WINDOW | NO_ACTIVATE, "Static", None, POPUP | CATCH_CLICKS,
            x, y, w, h, frame, None, None, None)
        if not self.window:
            return
        self._present(self.old)
        # Under tour cards and other apps
        above = user.GetWindow(frame, ABOVE)
        if above and user.GetWindowLongW(above, EX_STYLE) & TOPMOST:
            above = None
        user.SetWindowPos(self.window, above, 0, 0, 0, 0, SHOW_QUIETLY)

    def _present(self, sheet: _Sheet) -> None:
        size, origin = wintypes.SIZE(*sheet.size), wintypes.POINT(0, 0)
        user.UpdateLayeredWindow(self.window, None, None, ctypes.byref(size), sheet.dc,
                                 ctypes.byref(origin), 0, None, OPAQUE)
        self.shown = sheet

    def fits(self) -> bool:
        return bool(self.app.winfo_viewable()) and self.box == self._box()

    # Windows leaves painting for last
    def paint_below(self) -> None:
        if self.window:
            user.RedrawWindow(self.app.winfo_id(), None, None, PAINT_NOW)

    def _let_clicks(self, through: bool) -> None:
        style = user.GetWindowLongW(self.window, EX_STYLE)
        style = style | CLICK_THROUGH if through else style & ~CLICK_THROUGH
        user.SetWindowLongW(self.window, EX_STYLE, style)

    # False when both frames match
    def begin(self, morph: Morph | None) -> bool:
        if not self.window:
            return False
        if len(self.sheets) == 1:
            self.new, self.mixed = self._sheet(), self._sheet()
        self._read(self.new)
        gdi.GdiFlush()
        width, height = self.box[2:]
        if not same_bytes(self.old.pixels, self.new.pixels, width * height * 4):
            return False
        self.morph = morph
        if morph is not None:
            # Lift the element off its page
            if len(self.sheets) == 3:
                self.element, self.under = self._sheet(), self._sheet()
            self.element.copy(self.old.dc)
            # New page waits for its element
            self.under.copy(self.new.dc)
            self.under.fill(morph.end, morph.end_page)
            self.old.fill(morph.start, morph.start_page)
        self._let_clicks(True)
        return True

    # Fades follow the live page, morphs use one picture of it
    def show(self, progress: float) -> None:
        whole = (0, 0, *self.box[2:])
        mixed, morph = self.mixed, self.morph
        mixed.copy(self.old.dc)
        if morph is None:
            self._read(self.new)
            mixed.lay(whole, self.new, whole, progress)
        else:
            self._show_morph(morph, progress)
        self._present(mixed)
        # Wait for the monitor
        dwm.DwmFlush()

    def _show_morph(self, morph: Morph, t: float) -> None:
        mixed = self.mixed
        whole = (0, 0, *self.box[2:])
        box = tuple(_between(a, b, t) for a, b in zip(morph.start, morph.end))
        x, y, w, h = map(round, box)
        mixed.lay(whole, self.under, whole, min(1.0, t * 1.4))
        corner = round(morph.radius * 2)
        region = gdi.CreateRoundRectRgn(x, y, x + w + 1, y + h + 1, corner, corner)
        gdi.SelectClipRgn(mixed.dc, region)
        fade = max(0.0, min(1.0, (t - 0.1) / 0.6))
        mixed.fill(box, mix_colors(morph.start_color, morph.end_color, fade))
        if fade < 1:
            mixed.lay(box, self.element, morph.start, 1 - fade)
        mixed.lay(box, self.new, morph.end, fade)
        gdi.SelectClipRgn(mixed.dc, None)
        gdi.DeleteObject(region)

    # Next change starts from this frame
    def hold(self) -> None:
        if self.window and self.shown is not self.old:
            self.old.copy(self.shown.dc)
            self._present(self.old)
            self._let_clicks(False)

    def drop(self) -> None:
        if self.window:
            user.DestroyWindow(self.window)
            self.window = None
        for sheet in self.sheets:
            sheet.free()
        self.sheets = []
