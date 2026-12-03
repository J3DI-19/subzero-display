"""Windows presentation of a fully painted outgoing page during a tab change."""

import ctypes as ct
import time
import tkinter as tk
from ctypes import wintypes as wt

from motion import animations_enabled


WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
WS_POPUP = 0x80000000
SW_SHOWNOACTIVATE = 4
ULW_ALPHA = 2
GW_HWNDPREV = 3
DWMWA_CLOAKED = 14
RDW_INVALIDATE = 0x0001
RDW_ALLCHILDREN = 0x0080
RDW_UPDATENOW = 0x0100
SRCCOPY = 0x00CC0020
CAPTUREBLT = 0x40000000
FADE_SECONDS = 0.420


class Blend(ct.Structure):
    _fields_ = [("operation", ct.c_ubyte), ("flags", ct.c_ubyte),
                ("opacity", ct.c_ubyte), ("alpha_format", ct.c_ubyte)]


class BitmapHeader(ct.Structure):
    _fields_ = [("size", wt.DWORD), ("width", wt.LONG), ("height", wt.LONG),
                ("planes", wt.WORD), ("bits", wt.WORD), ("compression", wt.DWORD),
                ("image_size", wt.DWORD), ("x_resolution", wt.LONG), ("y_resolution", wt.LONG),
                ("colors", wt.DWORD), ("important_colors", wt.DWORD)]


def _api(library, name, result, *parameters):
    call = getattr(library, name)
    call.restype = result
    call.argtypes = parameters
    return call


_user = ct.windll.user32
_gdi = ct.windll.gdi32
_dwm = ct.windll.dwmapi
_parent = _api(_user, "GetParent", wt.HWND, wt.HWND)
_foreground = _api(_user, "GetForegroundWindow", wt.HWND)
_get_rect = _api(_user, "GetWindowRect", wt.BOOL, wt.HWND, ct.POINTER(wt.RECT))
_get_window = _api(_user, "GetWindow", wt.HWND, wt.HWND, wt.UINT)
_visible = _api(_user, "IsWindowVisible", wt.BOOL, wt.HWND)
_minimized = _api(_user, "IsIconic", wt.BOOL, wt.HWND)
_create_window = _api(_user, "CreateWindowExW", wt.HWND, wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
                      ct.c_int, ct.c_int, ct.c_int, ct.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, ct.c_void_p)
_show_window = _api(_user, "ShowWindow", wt.BOOL, wt.HWND, ct.c_int)
_destroy = _api(_user, "DestroyWindow", wt.BOOL, wt.HWND)
_update_layer = _api(_user, "UpdateLayeredWindow", wt.BOOL, wt.HWND, wt.HDC, ct.POINTER(wt.POINT),
                     ct.POINTER(wt.SIZE), wt.HDC, ct.POINTER(wt.POINT), wt.DWORD, ct.POINTER(Blend), wt.DWORD)
_redraw = _api(_user, "RedrawWindow", wt.BOOL, wt.HWND, ct.POINTER(wt.RECT), wt.HANDLE, wt.UINT)
_get_dc = _api(_user, "GetDC", wt.HDC, wt.HWND)
_release_dc = _api(_user, "ReleaseDC", ct.c_int, wt.HWND, wt.HDC)
_create_dc = _api(_gdi, "CreateCompatibleDC", wt.HDC, wt.HDC)
_create_dib = _api(_gdi, "CreateDIBSection", wt.HBITMAP, wt.HDC, ct.POINTER(BitmapHeader), wt.UINT,
                    ct.POINTER(ct.c_void_p), wt.HANDLE, wt.DWORD)
_select = _api(_gdi, "SelectObject", wt.HANDLE, wt.HDC, wt.HANDLE)
_delete_dc = _api(_gdi, "DeleteDC", wt.BOOL, wt.HDC)
_delete_object = _api(_gdi, "DeleteObject", wt.BOOL, wt.HANDLE)
_bitblt = _api(_gdi, "BitBlt", wt.BOOL, wt.HDC, ct.c_int, ct.c_int, ct.c_int, ct.c_int,
               wt.HDC, ct.c_int, ct.c_int, wt.DWORD)
_get_attribute = _api(_dwm, "DwmGetWindowAttribute", wt.LONG, wt.HWND, wt.DWORD, ct.c_void_p, wt.DWORD)
_flush_compositor = _api(_dwm, "DwmFlush", wt.LONG)


def _bounds(hwnd):
    extent = wt.RECT()
    if not _get_rect(hwnd, ct.byref(extent)):
        return None
    return extent.left, extent.top, extent.right, extent.bottom


def _overlapped(owner, extent, overlay):
    """Skip capture if another visible window covers any part of this pane."""
    left, top, right, bottom = extent
    above = _get_window(owner, GW_HWNDPREV)
    while above:
        if above != overlay and _visible(above) and not _minimized(above):
            other = _bounds(above)
            if other is not None:
                x0, y0, x1, y1 = other
                if x0 < right and x1 > left and y0 < bottom and y1 > top:
                    cloaked = wt.DWORD()
                    _get_attribute(above, DWMWA_CLOAKED, ct.byref(cloaked), ct.sizeof(cloaked))
                    if not cloaked.value:
                        return True
        above = _get_window(above, GW_HWNDPREV)
    return False


class SnapshotLayer:
    """An owned, nonactivating bitmap window faded by the Windows compositor."""

    def __init__(self, owner, extent, include_layer):
        left, top, right, bottom = extent
        self.position = wt.POINT(left, top)
        self.size = wt.SIZE(right - left, bottom - top)
        self.origin = wt.POINT(0, 0)
        self.window = self.bitmap = self.original = self.dc = None
        try:
            self.dc = _create_dc(None)
            if not self.dc:
                raise OSError("Could not create the page bitmap context")
            pixels = ct.c_void_p()
            header = BitmapHeader(ct.sizeof(BitmapHeader), self.size.cx, -self.size.cy, 1, 32)
            self.bitmap = _create_dib(self.dc, ct.byref(header), 0, ct.byref(pixels), None, 0)
            if not self.bitmap or not pixels.value:
                raise OSError("Could not allocate the page bitmap")
            self.original = _select(self.dc, self.bitmap)
            if not self.original:
                raise OSError("Could not select the page bitmap")
            screen = _get_dc(None)
            if not screen:
                raise OSError("Could not access the desktop drawing context")
            try:
                method = SRCCOPY | CAPTUREBLT if include_layer else SRCCOPY
                if not _bitblt(self.dc, 0, 0, self.size.cx, self.size.cy, screen, left, top, method):
                    raise OSError("Could not copy the outgoing page")
            finally:
                _release_dc(None, screen)
            flags = WS_EX_LAYERED | WS_EX_NOACTIVATE | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW
            self.window = _create_window(flags, "Static", None, WS_POPUP, left, top,
                                          self.size.cx, self.size.cy, owner, None, None, None)
            if not self.window or not self.opacity(255):
                raise OSError("Could not present the page bitmap")
            _show_window(self.window, SW_SHOWNOACTIVATE)
        except Exception:
            self.close()
            raise

    def opacity(self, value):
        blend = Blend(0, 0, value, 0)
        return _update_layer(self.window, None, ct.byref(self.position), ct.byref(self.size), self.dc,
                             ct.byref(self.origin), 0, ct.byref(blend), ULW_ALPHA)

    def close(self):
        if self.window:
            _destroy(self.window)
            self.window = None
        if self.original:
            _select(self.dc, self.original)
            self.original = None
        if self.bitmap:
            _delete_object(self.bitmap)
            self.bitmap = None
        if self.dc:
            _delete_dc(self.dc)
            self.dc = None


class PageTransition:
    def __init__(self, root):
        self.root = root
        self.owner = None
        self.layer = None
        self.job = None
        self.extent = None

    def cover(self, view):
        """Put the currently visible page on top before Tk remaps its children."""
        if not view.winfo_ismapped():
            self.finish()
            return
        self.owner = _parent(self.root.winfo_id())
        self.extent = _bounds(view.winfo_id())
        active_overlay = self.layer.window if self.layer else None
        if (not self.owner or _foreground() != self.owner or not self.extent or
                _overlapped(self.owner, self.extent, active_overlay)):
            self.finish()
            return
        left, top, right, bottom = self.extent
        if right <= left or bottom <= top:
            self.finish()
            return
        try:
            layer = SnapshotLayer(self.owner, self.extent, include_layer=bool(active_overlay))
        except OSError:
            self.finish()
            return
        # Create the replacement before releasing the current layer on a rapid repeat.
        self.finish()
        self.layer = layer

    def reveal(self, view, *, animate=False):
        if self.layer is None:
            return
        # Let Tk lay out the selected pane and finish its canvas paints under the snapshot.
        self.job = self.root.after_idle(self._prepare, view, animate and animations_enabled())

    def _prepare(self, view, animate):
        self.job = None
        if not self._valid(view):
            self.finish()
            return
        try:
            self.root.update_idletasks()
            _redraw(view.winfo_id(), None, None, RDW_INVALIDATE | RDW_ALLCHILDREN | RDW_UPDATENOW)
            _flush_compositor()
        except tk.TclError:
            self.finish()
            return
        if animate:
            self.job = self.root.after(16, self._step, view, None)
        else:
            self.finish()

    def _valid(self, view):
        return (self.layer is not None and self.root.state() in {"normal", "zoomed"} and
                _foreground() == self.owner and view.winfo_ismapped() and
                _bounds(view.winfo_id()) == self.extent)

    def _step(self, view, started):
        self.job = None
        now = time.monotonic()
        started = now if started is None else started
        progress = (now - started) / FADE_SECONDS
        if progress >= 1 or not self._valid(view):
            self.finish()
            return
        if not self.layer.opacity(round(255 * (1 - progress))):
            self.finish()
            return
        self.job = self.root.after(16, self._step, view, started)

    def finish(self):
        if self.job is not None:
            self.root.after_cancel(self.job)
            self.job = None
        if self.layer is not None:
            self.layer.close()
            self.layer = None
