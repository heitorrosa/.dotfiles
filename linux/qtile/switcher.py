"""Alt+Tab thumbnail switcher for Qtile (Windows-style hold-Alt switcher).

T1 wiring contract (config.py):

    import switcher
    # Alt+Tab: first press opens on the MRU window; presses while open advance.
    Key([mod], "Tab", lazy.function(switcher.next))
    # Optional reverse direction:
    Key([mod, "shift"], "Tab", lazy.function(switcher.previous))

``switcher.show(qtile)`` behaves the same as ``next`` on the first press and
advances while open. ``previous`` opens on the last item. ``commit(qtile)`` and
``cancel(qtile)`` are exported for programmatic use/tests.

While the popup is open, a Qtile timer polls XQueryKeymap every 50 ms:
releasing Alt commits the selected window; pressing Esc cancels. If X11/keymap
polling is unavailable, a 0.6 s fallback timer (reset on every Tab press)
commits. The popup never takes keyboard focus (keyboard_navigation=False), so
Alt+Tab continues to be delivered to Qtile's key bindings.

To reuse an existing MRU list from config.py, either let this module track focus
via hook.subscribe.client_focus (default) or instantiate
``switcher.Switcher(mru=_mru)`` and bind ``sw.next``/``sw.previous``.

Alt+Tab candidates are limited to the current group of the monitor under the
cursor (XQueryPointer root coordinates matched against qtile.screens geometry,
falling back to qtile.current_screen when the query is unavailable), including
its focused window. Win+Alt+Tab unions the current groups of every monitor.

Win+Tab task view (``switcher.task_view(qtile)``) opens a separate static grid
of all eligible windows, including the current one, in group/window order. It
reuses the same cached XComposite thumbnails and icon fallback, is navigable by
index with ``task_view_select(index)``, and commits with
``task_view_commit(qtile, index)`` or a click. Escape or ``task_view_cancel()``
closes it. Alt+Tab's MRU ``next``/``previous`` state machine is unchanged.

Dependencies: libqtile, qtile_extras (PopupGridLayout/PopupImage/PopupText),
cairocffi (bundled with Qtile), ctypes + libX11/libXcomposite (system).
No python-xlib, Pillow, PyQt, xdotool or ImageMagick are required.
"""

from __future__ import annotations

import contextlib
import ctypes
import ctypes.util
import math
import os
import shutil
import stat
import tempfile
import time

from libqtile import hook
from libqtile.log_utils import logger

try:
    from qtile_extras.popup.toolkit import PopupGridLayout, PopupImage, PopupText
except Exception:  # pragma: no cover - offline environments without qtile_extras
    PopupGridLayout = PopupImage = PopupText = None

try:
    import cairocffi
except Exception:  # pragma: no cover
    cairocffi = None

try:
    from xdg.IconTheme import getIconPath
except Exception:  # pragma: no cover
    getIconPath = None

# ---------------------------------------------------------------------------
# Configurable look and geometry (edit here or override on Switcher config)

COLS = 4
MAX_ROWS = 3
MAX_ITEMS = COLS * MAX_ROWS
THUMB_WIDTH = 220
THUMB_HEIGHT = 132
LABEL_HEIGHT = 44
ITEM_HEIGHT = THUMB_HEIGHT + LABEL_HEIGHT
MARGIN = 12

BG = "#1a1714"
BORDER = "#4a4035"
THUMB_BG = "#241f1b"
ACCENT = "#d2b48c"
FG = "#f2eee8"
FG_DIM = "#b3aba0"
FONT = "JetBrainsMono Nerd Font"
TITLE_FONTSIZE = 11
TITLE_MAX_CHARS = 30
ICON_FONTSIZE = 42
ICON_GLYPH = "\uf2d0"  # Nerd Font window-maximize fallback

POLL_INTERVAL = 0.05
FALLBACK_COMMIT_SECONDS = 0.6
TMP_BASE = "/tmp/opencode"

_EXCLUDED_WM_TYPES = {
    "desktop",
    "dock",
    "panel",
    "toolbar",
    "notification",
    "menu",
    "popup_menu",
    "dropdown_menu",
    "tooltip",
    "splash",
    "dnd",
}

# ---------------------------------------------------------------------------
# X11 / XComposite bindings via ctypes

_X11 = None
_XCOMP = None
_XLIB_TRIED = False
_XERR_COUNT = [0]


class _XWindowAttributes(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_int),
        ("y", ctypes.c_int),
        ("width", ctypes.c_int),
        ("height", ctypes.c_int),
        ("border_width", ctypes.c_int),
        ("depth", ctypes.c_int),
        ("visual", ctypes.c_void_p),
        ("root", ctypes.c_ulong),
        ("c_class", ctypes.c_int),
        ("bit_gravity", ctypes.c_int),
        ("win_gravity", ctypes.c_int),
        ("backing_store", ctypes.c_int),
        ("backing_planes", ctypes.c_ulong),
        ("backing_pixel", ctypes.c_ulong),
        ("save_under", ctypes.c_int),
        ("colormap", ctypes.c_ulong),
        ("map_installed", ctypes.c_int),
        ("map_state", ctypes.c_int),
        ("all_event_masks", ctypes.c_long),
        ("your_event_mask", ctypes.c_long),
        ("do_not_propagate_mask", ctypes.c_long),
        ("override_redirect", ctypes.c_int),
        ("screen", ctypes.c_void_p),
    ]


class _XImage(ctypes.Structure):
    # Only the prefix needed to read pixels; layout matches Xlib.h on 64-bit.
    _fields_ = [
        ("width", ctypes.c_int),
        ("height", ctypes.c_int),
        ("xoffset", ctypes.c_int),
        ("format", ctypes.c_int),
        ("data", ctypes.c_void_p),
        ("byte_order", ctypes.c_int),
        ("bitmap_unit", ctypes.c_int),
        ("bitmap_bit_order", ctypes.c_int),
        ("bitmap_pad", ctypes.c_int),
        ("depth", ctypes.c_int),
        ("bytes_per_line", ctypes.c_int),
        ("bits_per_pixel", ctypes.c_int),
        ("red_mask", ctypes.c_ulong),
        ("green_mask", ctypes.c_ulong),
        ("blue_mask", ctypes.c_ulong),
    ]


_XERR_CB_TYPE = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)


@_XERR_CB_TYPE
def _xerr_handler(_display, _event):
    _XERR_COUNT[0] += 1
    return 0


_XERR_CB_PTR = ctypes.cast(_xerr_handler, ctypes.c_void_p)


def _init_xlib():
    global _X11, _XCOMP, _XLIB_TRIED
    if _XLIB_TRIED:
        return _X11 is not None
    _XLIB_TRIED = True
    try:
        name = ctypes.util.find_library("X11") or "libX11.so.6"
        x11 = ctypes.CDLL(name)
        x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x11.XOpenDisplay.restype = ctypes.c_void_p
        x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        x11.XCloseDisplay.restype = ctypes.c_int
        x11.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        x11.XSync.restype = ctypes.c_int
        x11.XGetWindowAttributes.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_void_p,
        ]
        x11.XGetWindowAttributes.restype = ctypes.c_int
        x11.XGetImage.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
            ctypes.c_uint,
            ctypes.c_ulong,
            ctypes.c_int,
        ]
        x11.XGetImage.restype = ctypes.c_void_p
        x11.XDestroyImage.argtypes = [ctypes.c_void_p]
        x11.XDestroyImage.restype = ctypes.c_int
        x11.XFreePixmap.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        x11.XFreePixmap.restype = ctypes.c_int
        x11.XQueryKeymap.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_ubyte),
        ]
        x11.XQueryKeymap.restype = ctypes.c_int
        x11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        x11.XKeysymToKeycode.restype = ctypes.c_ubyte
        x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        x11.XDefaultRootWindow.restype = ctypes.c_ulong
        x11.XQueryPointer.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_uint),
        ]
        x11.XQueryPointer.restype = ctypes.c_int
        x11.XSetErrorHandler.argtypes = [ctypes.c_void_p]
        x11.XSetErrorHandler.restype = ctypes.c_void_p
        _X11 = x11
    except Exception:
        _X11 = None
        return False
    try:
        comp_name = ctypes.util.find_library("Xcomposite") or "libXcomposite.so.1"
        comp = ctypes.CDLL(comp_name)
        comp.XCompositeNameWindowPixmap.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        comp.XCompositeNameWindowPixmap.restype = ctypes.c_ulong
        _XCOMP = comp
    except Exception:
        _XCOMP = None
    return True


class _XErrorTrap:
    """Trap Xlib errors from one request without killing the process.

    Xlib's default error handler exits the process on BadWindow/BadMatch. The
    switcher runs inside Qtile, so every fallible request is wrapped in this
    temporary handler and followed by XSync to surface the error.
    """

    def __init__(self, dpy):
        self.dpy = dpy
        self.prev = None
        self.count = 0

    def __enter__(self):
        _XERR_COUNT[0] = 0
        self.prev = _X11.XSetErrorHandler(_XERR_CB_PTR)
        return self

    def __exit__(self, exc_type, exc, tb):
        with contextlib.suppress(Exception):
            _X11.XSync(self.dpy, 0)
        self.count = _XERR_COUNT[0]
        with contextlib.suppress(Exception):
            prev = ctypes.c_void_p(self.prev) if self.prev else ctypes.c_void_p(0)
            _X11.XSetErrorHandler(prev)
        return False


def _xopen():
    if not _init_xlib():
        return None
    try:
        dpy = _X11.XOpenDisplay(None)
    except Exception:
        dpy = None
    return dpy or None


def _xclose(dpy):
    if dpy and _X11 is not None:
        with contextlib.suppress(Exception):
            _X11.XCloseDisplay(dpy)


def _wid_of(win):
    wid = getattr(win, "wid", None)
    if wid is None:
        backend = getattr(win, "window", None)
        wid = getattr(backend, "wid", None)
    try:
        return int(wid) if wid else 0
    except Exception:
        return 0


def _window_attributes(dpy, wid):
    attrs = _XWindowAttributes()
    try:
        with _XErrorTrap(dpy) as trap:
            ok = _X11.XGetWindowAttributes(dpy, wid, ctypes.byref(attrs))
        if trap.count or not ok:
            return None
    except Exception:
        return None
    if attrs.width <= 0 or attrs.height <= 0:
        return None
    return attrs


def _capture_thumbnail(dpy, win, max_w, max_h, out_path):
    """Grab a mapped window via XComposite + XGetImage, scale, save PNG."""
    if dpy is None or _X11 is None or cairocffi is None:
        return False
    wid = _wid_of(win)
    if not wid:
        return False
    attrs = _window_attributes(dpy, wid)
    if attrs is None or attrs.map_state != 2:  # IsViewable; hidden groups are unmapped
        return False

    pixmap = 0
    if _XCOMP is not None:
        try:
            with _XErrorTrap(dpy) as trap:
                pixmap = _XCOMP.XCompositeNameWindowPixmap(dpy, wid)
            if trap.count:
                pixmap = 0
        except Exception:
            pixmap = 0

    imgp = None
    try:
        # Prefer the composited pixmap; fall back to the mapped window itself
        # when no compositor redirected the window.
        drawables = ([pixmap] if pixmap else []) + [wid]
        for drawable in drawables:
            try:
                with _XErrorTrap(dpy) as trap:
                    imgp = _X11.XGetImage(
                        dpy,
                        drawable,
                        0,
                        0,
                        attrs.width,
                        attrs.height,
                        ctypes.c_ulong(-1).value,
                        2,  # ZPixmap
                    )
                if trap.count:
                    imgp = None
                if imgp:
                    break
            except Exception:
                imgp = None
        if pixmap:
            with contextlib.suppress(Exception):
                with _XErrorTrap(dpy):
                    _X11.XFreePixmap(dpy, pixmap)
            pixmap = 0
        if not imgp:
            return False
        return _save_ximage_png(imgp, max_w, max_h, out_path)
    finally:
        if imgp:
            with contextlib.suppress(Exception):
                _X11.XDestroyImage(imgp)
        if pixmap:
            with contextlib.suppress(Exception):
                with _XErrorTrap(dpy):
                    _X11.XFreePixmap(dpy, pixmap)


_THUMB_CACHE = {}
_THUMB_CACHE_NAME = "qtile-switcher-cache"
_THUMB_CACHE_MAX_BYTES = 16 * 1024 * 1024
_THUMB_CACHE_MAX_AGE = 7 * 24 * 60 * 60
_THUMB_CACHE_TMP_MAX_AGE = 60 * 60


def _cacheable_wid(wid):
    return isinstance(wid, int) and not isinstance(wid, bool) and wid > 0


def _thumb_cache_ok(path):
    try:
        st = os.lstat(path)
        if not stat.S_ISREG(st.st_mode):
            return False
        if st.st_size <= 0 or st.st_size > _THUMB_CACHE_MAX_BYTES:
            return False
        with open(path, "rb") as fh:
            fh.read(1)
        return True
    except Exception:
        return False


def _thumb_cache_forget(path):
    for wid, cached_path in list(_THUMB_CACHE.items()):
        if cached_path == path:
            _THUMB_CACHE.pop(wid, None)


def _thumb_cache_name(name):
    return name.startswith("thumb_") and name.endswith(".png") and name[6:-4].isdigit()


def _thumb_cache_tmp_name(name):
    if not (name.startswith("thumb_") and name.endswith(".tmp")):
        return False
    middle = name[6:-4]
    if ".png." not in middle:
        return False
    wid_part, pid_part = middle.split(".png.", 1)
    return wid_part.isdigit() and pid_part.isdigit()


def _thumb_cache_dir():
    base = TMP_BASE if os.path.isdir(TMP_BASE) else tempfile.gettempdir()
    path = os.path.join(base, _THUMB_CACHE_NAME)
    try:
        if os.path.islink(path):
            return None
        if not os.path.exists(path):
            os.makedirs(path, mode=0o700, exist_ok=True)
        st = os.lstat(path)
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid():
            return None
        if stat.S_IMODE(st.st_mode) != 0o700:
            os.chmod(path, 0o700)
        return path
    except Exception:
        return None


def _thumb_cache_prune(now=None, max_age=_THUMB_CACHE_MAX_AGE):
    cache_dir = _thumb_cache_dir()
    if cache_dir is None:
        return 0
    current = time.time() if now is None else now
    removed = 0
    try:
        with os.scandir(cache_dir) as entries:
            for entry in entries:
                name = entry.name
                is_thumb = _thumb_cache_name(name)
                is_tmp = _thumb_cache_tmp_name(name)
                if not is_thumb and not is_tmp:
                    continue
                try:
                    st = entry.stat(follow_symlinks=False)
                except Exception:
                    continue
                if is_thumb:
                    stale = (
                        not stat.S_ISREG(st.st_mode)
                        or st.st_size <= 0
                        or st.st_size > _THUMB_CACHE_MAX_BYTES
                        or (current - st.st_mtime) > max_age
                    )
                else:
                    stale = not stat.S_ISREG(st.st_mode) or (
                        current - st.st_mtime
                    ) > _THUMB_CACHE_TMP_MAX_AGE
                if not stale:
                    continue
                try:
                    os.unlink(entry.path)
                except Exception:
                    continue
                removed += 1
                _thumb_cache_forget(entry.path)
    except Exception:
        pass
    return removed


def _thumb_cache_get(wid):
    if not _cacheable_wid(wid):
        return None
    path = _THUMB_CACHE.get(wid)
    if path:
        if _thumb_cache_ok(path):
            return path
        _THUMB_CACHE.pop(wid, None)
    cache_dir = _thumb_cache_dir()
    if cache_dir is None:
        return None
    disk = os.path.join(cache_dir, f"thumb_{wid}.png")
    if _thumb_cache_ok(disk):
        _THUMB_CACHE[wid] = disk
        return disk
    try:
        st = os.lstat(disk)
        if stat.S_ISREG(st.st_mode) or stat.S_ISLNK(st.st_mode):
            os.unlink(disk)
    except Exception:
        pass
    return None


def _thumb_cache_put(wid, src_path):
    if not _cacheable_wid(wid) or not src_path:
        return None
    if not _thumb_cache_ok(src_path):
        return None
    cache_dir = _thumb_cache_dir()
    if cache_dir is None:
        return None
    dst = os.path.join(cache_dir, f"thumb_{wid}.png")
    tmp = f"{dst}.{os.getpid()}.tmp"
    try:
        shutil.copyfile(src_path, tmp)
        os.replace(tmp, dst)
    except Exception:
        with contextlib.suppress(Exception):
            os.remove(tmp)
        return None
    _THUMB_CACHE[wid] = dst
    _thumb_cache_prune()
    return dst


def _resolve_thumbnail(dpy, win, max_w, max_h, out_path):
    """Capture a fresh thumbnail, caching it per wid, or reuse the last good one."""
    wid = _wid_of(win)
    if dpy is not None and _capture_thumbnail(dpy, win, max_w, max_h, out_path):
        cached = _thumb_cache_put(wid, out_path)
        return cached or out_path
    return _thumb_cache_get(wid)


def _mask_info(mask):
    if not mask:
        return 0, 1
    shift = (mask & -mask).bit_length() - 1
    return shift, mask >> shift


def _save_ximage_png(imgp, max_w, max_h, out_path):
    try:
        img = ctypes.cast(imgp, ctypes.POINTER(_XImage)).contents
        w, h = int(img.width), int(img.height)
        if w <= 0 or h <= 0 or not img.data:
            return False
        stride = int(img.bytes_per_line)
        bpp = int(img.bits_per_pixel)
        if stride <= 0 or bpp <= 0:
            return False
        raw = ctypes.string_at(img.data, stride * h)
        packed = bytearray(w * h * 4)
        # XGetImage on an XComposite pixmap returns zero masks on some Xlib
        # versions even though pixels are standard 32-bit BGRX.
        r_mask = img.red_mask or 0xFF0000
        g_mask = img.green_mask or 0xFF00
        b_mask = img.blue_mask or 0xFF

        if (
            bpp == 32
            and img.byte_order == 0
            and r_mask == 0xFF0000
            and g_mask == 0xFF00
            and b_mask == 0xFF
        ):
            if stride == w * 4:
                packed[:] = raw
            else:
                row = w * 4
                for y in range(h):
                    packed[y * row : (y + 1) * row] = raw[
                        y * stride : y * stride + row
                    ]
            packed[3::4] = b"\xff" * (w * h)
        else:
            rshift, rmax = _mask_info(r_mask)
            gshift, gmax = _mask_info(g_mask)
            bshift, bmax = _mask_info(b_mask)
            step = bpp // 8
            order = "little" if img.byte_order == 0 else "big"
            pos = 0
            for y in range(h):
                base = y * stride
                for x in range(w):
                    off = base + x * step
                    val = int.from_bytes(raw[off : off + step], order)
                    r = ((val & r_mask) >> rshift) * 255 // rmax
                    g = ((val & g_mask) >> gshift) * 255 // gmax
                    b = ((val & b_mask) >> bshift) * 255 // bmax
                    packed[pos] = b
                    packed[pos + 1] = g
                    packed[pos + 2] = r
                    packed[pos + 3] = 0xFF
                    pos += 4

        scale = min(max_w / w, max_h / h, 1.0)
        dw = max(1, int(round(w * scale)))
        dh = max(1, int(round(h * scale)))
        src = cairocffi.ImageSurface.create_for_data(
            packed, cairocffi.FORMAT_ARGB32, w, h, w * 4
        )
        dst = cairocffi.ImageSurface(cairocffi.FORMAT_ARGB32, dw, dh)
        ctx = cairocffi.Context(dst)
        ctx.scale(dw / w, dh / h)
        ctx.set_source_surface(src, 0, 0)
        ctx.paint()
        dst.write_to_png(out_path)
        with contextlib.suppress(Exception):
            src.finish()
            dst.finish()
        return os.path.isfile(out_path) and os.path.getsize(out_path) > 0
    except Exception:
        logger.exception("Alt+Tab thumbnail conversion failed")
        return False


# ---------------------------------------------------------------------------
# Window metadata / MRU helpers


def _wm_type(win):
    try:
        backend = getattr(win, "window", None)
        getter = getattr(backend, "get_wm_type", None)
        if callable(getter):
            return getter()
        getter = getattr(win, "get_wm_type", None)
        if callable(getter):
            return getter()
    except Exception:
        pass
    return getattr(win, "wm_type", None)


def _is_ignored(win):
    wt = _wm_type(win)
    if not wt:
        return False
    wt = str(wt).lower()
    if wt.startswith("_net_wm_window_type_"):
        wt = wt[len("_net_wm_window_type_") :]
    return wt in _EXCLUDED_WM_TYPES


def _valid_window(win, current=None):
    if win is None:
        return False
    try:
        if getattr(win, "group", None) is None:
            return False
        group = win.group
        windows = getattr(group, "windows", None)
        if windows is not None and win not in windows:
            return False
        if _is_ignored(win):
            return False
        return True
    except Exception:
        return False


def _remember(mru_list, win):
    if win is None or mru_list is None:
        return
    try:
        if win in mru_list:
            mru_list.remove(win)
        mru_list.insert(0, win)
        del mru_list[64:]
    except Exception:
        pass


_MRU = []


def _on_client_focus(win):
    _remember(_MRU, win)


def _register_hook():
    try:
        # Idempotent: hook.Subscribe._subscribe avoids adding the same func twice.
        hook.subscribe.client_focus(_on_client_focus)
    except Exception:
        pass


_register_hook()


def _pointer_root_xy():
    """Return the X pointer's root coordinates via XQueryPointer, or None."""
    if not _init_xlib() or _X11 is None:
        return None
    dpy = _xopen()
    if not dpy:
        return None
    try:
        root = _X11.XDefaultRootWindow(dpy)
        root_ret = ctypes.c_ulong()
        child_ret = ctypes.c_ulong()
        root_x = ctypes.c_int()
        root_y = ctypes.c_int()
        win_x = ctypes.c_int()
        win_y = ctypes.c_int()
        mask = ctypes.c_uint()
        ok = _X11.XQueryPointer(
            dpy,
            root,
            ctypes.byref(root_ret),
            ctypes.byref(child_ret),
            ctypes.byref(root_x),
            ctypes.byref(root_y),
            ctypes.byref(win_x),
            ctypes.byref(win_y),
            ctypes.byref(mask),
        )
        if not ok:
            return None
        return int(root_x.value), int(root_y.value)
    except Exception:
        return None
    finally:
        _xclose(dpy)


def _screen_at_xy(qtile, x, y):
    """Return the screen containing root coordinates (x, y), or None."""
    finder = getattr(qtile, "find_screen", None)
    if callable(finder):
        try:
            screen = finder(x, y)
            if screen is not None:
                return screen
        except Exception:
            pass
    try:
        screens = list(getattr(qtile, "screens", None) or [])
    except Exception:
        screens = []
    for screen in screens:
        try:
            sx = int(screen.x)
            sy = int(screen.y)
            sw = int(screen.width)
            sh = int(screen.height)
        except Exception:
            continue
        if sw > 0 and sh > 0 and sx <= x < sx + sw and sy <= y < sy + sh:
            return screen
    return None


def _pointer_screen(qtile):
    """Return the cursor's monitor screen, falling back to current_screen."""
    try:
        screens = list(getattr(qtile, "screens", None) or [])
    except Exception:
        screens = []
    if screens:
        xy = _pointer_root_xy()
        if xy is not None:
            try:
                screen = _screen_at_xy(qtile, xy[0], xy[1])
                if screen is not None:
                    return screen
            except Exception:
                pass
    return getattr(qtile, "current_screen", None)


def _active_group(qtile, current=None):
    """Return the cursor screen's current group, with active-screen fallbacks."""
    try:
        screen = _pointer_screen(qtile)
        if screen is None:
            screen = getattr(qtile, "current_screen", None)
        group = getattr(screen, "group", None) if screen is not None else None
        if group is not None:
            return group
    except Exception:
        pass
    try:
        group = getattr(qtile, "current_group", None)
        if group is not None:
            return group
    except Exception:
        pass
    if current is None:
        try:
            current = getattr(qtile, "current_window", None)
        except Exception:
            current = None
    try:
        return getattr(current, "group", None) if current is not None else None
    except Exception:
        return None


def _pair_group_members(qtile, active_group):
    """Return the active group plus its persistent workspace pair partner."""
    if active_group is None:
        return []
    members = [active_group]
    name = getattr(active_group, "name", "") or ""
    if not name:
        return members
    try:
        known = getattr(qtile, "groups_map", None)
        if not isinstance(known, dict):
            known = {
                getattr(g, "name", ""): g
                for g in (getattr(qtile, "groups", None) or [])
            }
    except Exception:
        known = {}
    partners = []
    if name.endswith("b") and len(name) > 1:
        partners.append(name[:-1])
    partners.append(name + "b")
    for partner_name in partners:
        partner = known.get(partner_name)
        if partner is not None and partner not in members:
            members.append(partner)
    return members


def _all_monitor_groups(qtile, active_group=None):
    """Return the distinct current groups shown on every monitor screen."""
    groups = []
    try:
        for screen in getattr(qtile, "screens", None) or []:
            group = getattr(screen, "group", None)
            if group is not None and group not in groups:
                groups.append(group)
    except Exception:
        pass
    if active_group is not None and active_group not in groups:
        groups.append(active_group)
    return groups


def ordered_candidates(
    qtile, current=None, mru=None, include_pair=False, all_monitors=False
):
    """Return eligible windows for the cursor monitor (or union) in MRU order."""
    candidates = []
    seen = []
    active_group = _active_group(qtile, current)
    if all_monitors:
        allowed_groups = _all_monitor_groups(qtile, active_group)
    elif include_pair:
        allowed_groups = _pair_group_members(qtile, active_group)
    else:
        allowed_groups = []

    def add(win):
        if not _valid_window(win):
            return
        if all_monitors or include_pair:
            if (
                active_group is not None
                and getattr(win, "group", None) not in allowed_groups
            ):
                return
        elif (
            active_group is not None
            and getattr(win, "group", None) is not active_group
        ):
            return
        for other in seen:
            if other is win:
                return
        seen.append(win)
        candidates.append(win)

    for source in (mru, _MRU):
        if source:
            for win in list(source):
                add(win)

    groups = []
    try:
        if active_group is not None:
            groups.append(active_group)
            if all_monitors or include_pair:
                for partner in allowed_groups:
                    if partner is not active_group:
                        groups.append(partner)
        else:
            if all_monitors:
                for partner in allowed_groups:
                    if partner not in groups:
                        groups.append(partner)
            else:
                for group in getattr(qtile, "groups", None) or []:
                    groups.append(group)
    except Exception:
        pass
    for group in groups:
        try:
            for win in reversed(getattr(group, "focus_history", None) or []):
                add(win)
            for win in getattr(group, "windows", None) or []:
                add(win)
        except Exception:
            continue

    # Catch any managed windows not in groups' lists (e.g. scratchpad edge cases).
    try:
        for win in (getattr(qtile, "windows_map", None) or {}).values():
            add(win)
    except Exception:
        pass
    return candidates


def _preferred_index(candidates, current=None):
    """Start on the most recent non-current window, else index 0."""
    for i, win in enumerate(candidates):
        if win is not current:
            return i
    return 0


def all_candidates(qtile):
    """Return all eligible windows in static group/window order, including current."""
    candidates = []
    seen = []

    def add(win):
        if not _valid_window(win, None):
            return
        for other in seen:
            if other is win:
                return
        seen.append(win)
        candidates.append(win)

    groups = []
    try:
        for group in getattr(qtile, "groups", None) or []:
            groups.append(group)
    except Exception:
        pass
    for group in groups:
        try:
            for win in getattr(group, "windows", None) or []:
                add(win)
        except Exception:
            continue
    try:
        for win in (getattr(qtile, "windows_map", None) or {}).values():
            add(win)
    except Exception:
        pass
    return candidates


def _window_label(win):
    title = (getattr(win, "name", None) or "").strip()
    app = ""
    try:
        wm_class = win.get_wm_class()
        if isinstance(wm_class, str):
            parts = [wm_class]
        else:
            parts = [str(p) for p in (wm_class or []) if p]
        if parts:
            app = parts[-1]
    except Exception:
        pass
    if app and title:
        label = f"{app} - {title}"
    else:
        label = app or title or "window"
    return label[:TITLE_MAX_CHARS]


def _window_icon(win):
    if getIconPath is None:
        return None
    names = []
    try:
        wm_class = win.get_wm_class()
        parts = [wm_class] if isinstance(wm_class, str) else list(wm_class or [])
        for part in parts:
            if part:
                names.append(str(part))
                names.append(str(part).lower())
    except Exception:
        pass
    try:
        icon_name = win.get_wm_icon_name()
        if icon_name:
            names.append(str(icon_name))
            names.append(str(icon_name).lower())
    except Exception:
        pass
    seen = set()
    for name in names:
        if not name or name in seen:
            continue
        seen.add(name)
        for size in (32, 48, 24, 16):
            try:
                path = getIconPath(name, size=size, extensions=["png"])
            except Exception:
                continue
            if path and os.path.isfile(path):
                return path
    return None


def focus_window(qtile, win):
    """Raise/focus win, restoring hidden groups/minimized windows if needed."""
    try:
        if win is None or getattr(win, "group", None) is None:
            return False
        group = win.group
        screen = getattr(qtile, "current_screen", None)
        group_screen = getattr(group, "screen", None)
        if screen is not None and group_screen is None:
            screen.set_group(group, save_prev=True, warp=False)
        elif screen is not None and group_screen is not screen:
            screens = list(getattr(qtile, "screens", []) or [])
            qtile.focus_screen(screens.index(group_screen), warp=False)
        if getattr(win, "minimized", False):
            win.minimized = False
        if getattr(win, "hidden", False):
            win.unhide()
        try:
            group.focus(win, warp=False)
        except TypeError:
            try:
                group.focus(win, False)
            except TypeError:
                group.focus(win)
        if getattr(win, "floating", False):
            win.bring_to_front()
        return True
    except Exception:
        logger.exception("Alt+Tab focus failed")
        return False


# ---------------------------------------------------------------------------
# Switcher controller


class Switcher:
    _auto_commit_on_alt_release = True

    def __init__(self, mru=None):
        self._external_mru = mru
        self.qtile = None
        self.popup = None
        self.candidates = []
        self.index = 0
        self._items = []
        self._display = None
        self._tmpdir = None
        self._poll_timer = None
        self._fallback_timer = None
        self._fallback_active = False
        self._keymap_alt = []
        self._keymap_esc = []
        self._generation = 0

    @property
    def is_open(self):
        popup = self.popup
        if popup is None:
            return False
        return not (
            getattr(popup, "finalized", False)
            or getattr(popup, "_killed", False)
        )

    def show(self, qtile, mru=None, include_pair=False, all_monitors=False):
        if qtile is None:
            return False
        if self.is_open:
            return self._advance(1)
        current = getattr(qtile, "current_window", None)
        if PopupGridLayout is None:
            cands = ordered_candidates(
                qtile, mru=mru or self._external_mru,
                include_pair=include_pair, all_monitors=all_monitors,
            )
            if cands:
                win = cands[_preferred_index(cands, current)]
                _remember(_MRU, win)
                return focus_window(qtile, win)
            return False
        _register_hook()
        candidates = ordered_candidates(
            qtile, current=current, mru=mru or self._external_mru,
            include_pair=include_pair, all_monitors=all_monitors,
        )
        if not candidates:
            return False
        self._cleanup()
        self.qtile = qtile
        self.candidates = candidates[:MAX_ITEMS]
        self.index = _preferred_index(self.candidates, current)
        self._generation += 1
        try:
            self._open_popup(qtile)
        except Exception:
            logger.exception("Alt+Tab popup failed; focusing MRU window")
            win = self.candidates[self.index] if self.candidates else None
            self._cleanup()
            if win is not None:
                _remember(_MRU, win)
                focus_window(qtile, win)
            return False
        return True

    def next(self, qtile=None, include_pair=False, all_monitors=False):
        if not self.is_open:
            if qtile is None:
                return False
            return self.show(
                qtile, include_pair=include_pair, all_monitors=all_monitors
            )
        return self._advance(1)

    def previous(self, qtile=None, include_pair=False, all_monitors=False):
        if not self.is_open:
            if qtile is None:
                return False
            if not self.show(
                qtile, include_pair=include_pair, all_monitors=all_monitors
            ):
                return False
            self.index = len(self.candidates) - 1
            self._apply_selection()
            if self._fallback_active:
                self._schedule_fallback()
            return True
        return self._advance(-1)

    def commit(self, qtile=None):
        if not self.is_open:
            return False
        win = (
            self.candidates[self.index % len(self.candidates)]
            if self.candidates
            else None
        )
        q = qtile or self.qtile
        self._cleanup()
        if win is not None:
            _remember(_MRU, win)
            if self._external_mru is not None and self._external_mru is not _MRU:
                _remember(self._external_mru, win)
            if q is not None:
                focus_window(q, win)
        return True

    def cancel(self, qtile=None):
        if not self.is_open:
            return False
        self._cleanup()
        return True

    def reset(self):
        self._cleanup()

    # -- internal -----------------------------------------------------------

    def _advance(self, delta):
        if not self.candidates:
            return False
        self.index = (self.index + delta) % len(self.candidates)
        self._apply_selection()
        if self._fallback_active:
            self._schedule_fallback()
        return True

    def _commit_to(self, win):
        q = self.qtile
        self._cleanup()
        if win is not None:
            _remember(_MRU, win)
            if self._external_mru is not None and self._external_mru is not _MRU:
                _remember(self._external_mru, win)
            if q is not None:
                focus_window(q, win)

    def _open_popup(self, qtile):
        dpy = _xopen()
        self._display = dpy
        tmp_base = TMP_BASE if os.path.isdir(TMP_BASE) else None
        self._tmpdir = tempfile.mkdtemp(prefix="qtile-switcher-", dir=tmp_base)
        n = len(self.candidates)
        cols = max(1, min(COLS, n))
        grid_rows = max(1, math.ceil(n / cols))
        popup_w = MARGIN * 2 + cols * THUMB_WIDTH
        popup_h = MARGIN * 2 + grid_rows * ITEM_HEIGHT
        grid_rows_total = grid_rows * 4
        controls = []
        items = []

        for i, win in enumerate(self.candidates):
            row, col = divmod(i, cols)
            out_path = os.path.join(self._tmpdir, f"thumb_{i}.png")
            thumb_path = _resolve_thumbnail(
                dpy, win, THUMB_WIDTH, THUMB_HEIGHT, out_path
            )
            icon_path = None if thumb_path else _window_icon(win)

            def on_click(w=win):
                self._commit_to(w)

            callbacks = {"Button1": on_click}
            image_kwargs = dict(
                row=row * 4,
                col=col,
                row_span=3,
                col_span=1,
                background=THUMB_BG,
                highlight=ACCENT,
                highlight_method="border",
                highlight_border=2,
                highlight_radius=6,
                can_focus=False,
                mouse_callbacks=callbacks,
            )
            if thumb_path or icon_path:
                try:
                    thumb = PopupImage(
                        filename=thumb_path or icon_path, **image_kwargs
                    )
                except Exception:
                    logger.exception("Alt+Tab image control failed")
                    thumb = PopupText(
                        text=ICON_GLYPH,
                        font=FONT,
                        fontsize=ICON_FONTSIZE,
                        foreground=FG_DIM,
                        h_align="center",
                        v_align="middle",
                        **image_kwargs,
                    )
            else:
                thumb = PopupText(
                    text=ICON_GLYPH,
                    font=FONT,
                    fontsize=ICON_FONTSIZE,
                    foreground=FG_DIM,
                    h_align="center",
                    v_align="middle",
                    **image_kwargs,
                )
            label = PopupText(
                text=_window_label(win),
                font=FONT,
                fontsize=TITLE_FONTSIZE,
                foreground=FG,
                foreground_highlighted=BG,
                h_align="center",
                v_align="middle",
                background=THUMB_BG,
                highlight=ACCENT,
                highlight_method="block",
                highlight_radius=6,
                can_focus=False,
                mouse_callbacks=callbacks,
                row=row * 4 + 3,
                col=col,
                row_span=1,
                col_span=1,
            )
            controls.extend([thumb, label])
            items.append({"win": win, "controls": [thumb, label]})

        self._items = items
        popup = PopupGridLayout(
            qtile,
            rows=grid_rows_total,
            cols=cols,
            controls=controls,
            width=popup_w,
            height=popup_h,
            margin=MARGIN,
            background=BG,
            border=BORDER,
            border_width=1,
            opacity=1,
            close_on_click=False,
            keyboard_navigation=False,
            initial_focus=None,
            hide_on_mouse_leave=False,
            hide_on_timeout=0,
        )
        self.popup = popup
        popup.show(centered=True)
        self._apply_selection()
        self._start_keymap_poll()

    def _apply_selection(self):
        if not self.is_open:
            return
        for i, item in enumerate(self._items):
            selected = i == self.index
            for control in item["controls"]:
                control._highlight = selected
        try:
            self.popup.draw()
        except Exception:
            logger.exception("Alt+Tab redraw failed")

    def _start_keymap_poll(self):
        if self._display is not None and _X11 is not None:
            try:
                alt_codes = []
                for sym in (0xFFE9, 0xFFEA):  # XK_Alt_L, XK_Alt_R
                    code = _X11.XKeysymToKeycode(self._display, sym)
                    if code:
                        alt_codes.append(int(code))
                esc_code = _X11.XKeysymToKeycode(self._display, 0xFF1B)  # XK_Escape
                self._keymap_alt = alt_codes
                self._keymap_esc = [int(esc_code)] if esc_code else []
            except Exception:
                self._keymap_alt = []
                self._keymap_esc = []
        else:
            self._keymap_alt = []
            self._keymap_esc = []
        self._fallback_active = False
        if self._auto_commit_on_alt_release and not self._keymap_alt:
            self._fallback_active = True
            self._schedule_fallback()
            return
        if not self._auto_commit_on_alt_release and not self._keymap_esc:
            return
        self._poll_timer = self.qtile.call_later(
            POLL_INTERVAL, self._poll_tick, self._generation
        )

    def _query_keymap(self):
        if _X11 is None or self._display is None:
            return None
        try:
            keymap = (ctypes.c_ubyte * 32)()
            ok = _X11.XQueryKeymap(self._display, keymap)
            if not ok:
                return None
            bits = bytes(keymap)
        except Exception:
            return None

        def down(code):
            return 0 < code < 256 and bool(bits[code >> 3] & (1 << (code & 7)))

        alt_down = any(down(code) for code in self._keymap_alt)
        esc_down = any(down(code) for code in self._keymap_esc)
        return alt_down, esc_down

    def _poll_tick(self, generation):
        self._poll_timer = None
        if not self.is_open or generation != self._generation:
            return
        state = self._query_keymap()
        if state is None:
            if self._auto_commit_on_alt_release:
                self._fallback_active = True
                self._schedule_fallback()
            return
        alt_down, esc_down = state
        if esc_down:
            self.cancel()
            return
        if self._auto_commit_on_alt_release and not alt_down:
            self.commit()
            return
        self._poll_timer = self.qtile.call_later(
            POLL_INTERVAL, self._poll_tick, generation
        )

    def _schedule_fallback(self):
        self._cancel_fallback_timer()
        if not self.is_open or self.qtile is None:
            return

        def fire(generation):
            self._fallback_timer = None
            if self.is_open and generation == self._generation:
                self.commit()

        self._fallback_timer = self.qtile.call_later(
            FALLBACK_COMMIT_SECONDS, fire, self._generation
        )

    def _cancel_poll_timer(self):
        handle = self._poll_timer
        self._poll_timer = None
        if handle is not None:
            with contextlib.suppress(Exception):
                handle.cancel()

    def _cancel_fallback_timer(self):
        handle = self._fallback_timer
        self._fallback_timer = None
        if handle is not None:
            with contextlib.suppress(Exception):
                handle.cancel()

    def _cleanup(self):
        self._generation += 1
        self._cancel_poll_timer()
        self._cancel_fallback_timer()
        self._fallback_active = False
        popup = self.popup
        self.popup = None
        if popup is not None and not (
            getattr(popup, "finalized", False)
            or getattr(popup, "_killed", False)
        ):
            try:
                popup.kill()
            except Exception:
                with contextlib.suppress(Exception):
                    popup.hide()
        tmpdir = self._tmpdir
        self._tmpdir = None
        if tmpdir:
            shutil.rmtree(tmpdir, ignore_errors=True)
        dpy = self._display
        self._display = None
        _xclose(dpy)
        self.candidates = []
        self._items = []
        self.index = 0
        self.qtile = None
        self._keymap_alt = []
        self._keymap_esc = []


class TaskView(Switcher):
    """Static all-windows thumbnail grid for Win+Tab."""

    _auto_commit_on_alt_release = False

    def show(self, qtile, mru=None):
        if qtile is None:
            return False
        if self.is_open:
            return True
        if PopupGridLayout is None:
            cands = all_candidates(qtile)[:MAX_ITEMS]
            if cands:
                _remember(_MRU, cands[0])
                return focus_window(qtile, cands[0])
            return False
        _register_hook()
        candidates = all_candidates(qtile)[:MAX_ITEMS]
        if not candidates:
            return False
        self._cleanup()
        self.qtile = qtile
        self.candidates = candidates
        self.index = 0
        self._generation += 1
        try:
            self._open_popup(qtile)
        except Exception:
            logger.exception("Task view popup failed; focusing first window")
            win = self.candidates[0] if self.candidates else None
            self._cleanup()
            if win is not None:
                _remember(_MRU, win)
                focus_window(qtile, win)
            return False
        return True

    def select(self, index):
        if not self.is_open:
            return False
        if isinstance(index, bool) or not isinstance(index, int):
            return False
        if index < 0 or index >= len(self.candidates):
            return False
        self.index = index
        self._apply_selection()
        return True

    def commit_at(self, index, qtile=None):
        if not self.is_open:
            return False
        if isinstance(index, bool) or not isinstance(index, int):
            return False
        if index < 0 or index >= len(self.candidates):
            return False
        self.index = index
        self._apply_selection()
        return self.commit(qtile)


_DEFAULT = Switcher()
_TASK_VIEW = TaskView()


def show(qtile, mru=None, include_pair=False, all_monitors=False):
    return _DEFAULT.show(
        qtile, mru=mru, include_pair=include_pair, all_monitors=all_monitors
    )


def next(qtile=None, mru=None, include_pair=False, all_monitors=False):
    if not _DEFAULT.is_open and mru is not None:
        _DEFAULT._external_mru = mru
    return _DEFAULT.next(
        qtile, include_pair=include_pair, all_monitors=all_monitors
    )


def previous(qtile=None, mru=None, include_pair=False, all_monitors=False):
    if not _DEFAULT.is_open and mru is not None:
        _DEFAULT._external_mru = mru
    return _DEFAULT.previous(
        qtile, include_pair=include_pair, all_monitors=all_monitors
    )


def commit(qtile=None):
    return _DEFAULT.commit(qtile)


def cancel(qtile=None):
    return _DEFAULT.cancel(qtile)


def reset():
    _DEFAULT.reset()


def task_view(qtile):
    return _TASK_VIEW.show(qtile)


def task_view_select(index):
    return _TASK_VIEW.select(index)


def task_view_commit(qtile=None, index=None):
    if index is None:
        return _TASK_VIEW.commit(qtile)
    return _TASK_VIEW.commit_at(index, qtile)


def task_view_cancel():
    return _TASK_VIEW.cancel()


def task_view_reset():
    _TASK_VIEW.reset()


# ---------------------------------------------------------------------------
# Offline self-check (no X required)


def _self_test():
    class FakeGroup:
        def __init__(self, name):
            self.name = name
            self.windows = []
            self.focus_history = []
            self.screen = None

    class FakeWindow:
        def __init__(self, name, group, wm_type="normal"):
            self.name = name
            self.group = group
            self.wm_type = wm_type
            self.wid = 0
            self.floating = False
            self.minimized = False
            self.hidden = False
            group.windows.append(self)

        def get_wm_class(self):
            return ("test", self.name)

        def get_wm_icon_name(self):
            return None

        def get_wm_type(self):
            return self.wm_type

    class FakeQtile:
        def __init__(self, groups, current):
            self.groups = groups
            self.current_group = current.group
            self.current_window = current
            self.windows_map = {}
            self.current_screen = None
            self.screens = []

        def call_later(self, delay, func, *args):
            class _Timer:
                def cancel(self):
                    pass

            return _Timer()

    g1 = FakeGroup("g1")
    scratch = FakeGroup("scratchpad")
    cur = FakeWindow("current", g1)
    a = FakeWindow("a", g1)
    b = FakeWindow("b", g1)
    f = FakeWindow("scratch", scratch)
    dock = FakeWindow("dock", g1, wm_type="dock")
    desk = FakeWindow("desk", g1, wm_type="desktop")
    dead_group = FakeGroup("old")
    dead = FakeWindow("dead", dead_group)
    dead_group.windows.remove(dead)  # window no longer managed
    g1.focus_history = [cur, a, b]
    scratch.focus_history = [f]
    q = FakeQtile([g1, scratch], cur)
    q.windows_map = {
        id(cur): cur,
        id(a): a,
        id(b): b,
        id(f): f,
        id(dock): dock,
        id(desk): desk,
        id(dead): dead,
    }

    mru = [cur, b, dead, a, f, dock, desk]
    got = ordered_candidates(q, current=cur, mru=mru)
    assert got == [cur, b, a], [w.name for w in got]
    assert (
        f not in got
        and dock not in got
        and desk not in got
        and dead not in got
        and cur in got
    )

    # MRU list is preferred over group fallback order, filters other groups,
    # and deduplicates windows.
    got2 = ordered_candidates(q, current=a, mru=[f, b])
    assert got2 == [b, a, cur], [w.name for w in got2]
    assert f not in got2 and a in got2 and cur in got2

    # No current parameter still includes the focused window from qtile.
    got3 = ordered_candidates(q, mru=[cur, b, a, f])
    assert got3 == [cur, b, a], [w.name for w in got3]

    # Switching active workspace excludes other-group windows, including MRU
    # entries, while keeping that workspace's focused window.
    q3 = FakeQtile([g1, scratch], f)
    q3.windows_map = q.windows_map
    alt3 = ordered_candidates(q3, current=f, mru=[cur, b, a, f])
    assert alt3 == [f], [w.name for w in alt3]
    assert f in alt3 and cur not in alt3 and a not in alt3

    # Active screen's group wins when current_screen.group is available.
    class FakeScreen:
        group = scratch

    q3.current_screen = FakeScreen()
    q3.current_group = g1
    alt_screen = ordered_candidates(q3, current=f, mru=[cur, b, a, f])
    assert alt_screen == [f], [w.name for w in alt_screen]
    assert cur not in alt_screen and a not in alt_screen

    # Two-window desktop: Alt+Tab and task view include the focused window.
    g2 = FakeGroup("g2")
    cur2 = FakeWindow("focused", g2)
    other = FakeWindow("other", g2)
    g2.focus_history = [cur2, other]
    q2 = FakeQtile([g2], cur2)
    q2.windows_map = {id(cur2): cur2, id(other): other}
    alt2 = ordered_candidates(q2, current=cur2, mru=[cur2, other])
    assert alt2 == [cur2, other], [w.name for w in alt2]
    assert cur2 in alt2
    view2 = all_candidates(q2)
    assert view2 == [cur2, other], [w.name for w in view2]
    assert _preferred_index(alt2, cur2) == 1
    assert _preferred_index([cur2], cur2) == 0

    # Task view includes the current window in static group/window order.
    all_win = all_candidates(q)
    assert all_win == [cur, a, b, f], [w.name for w in all_win]
    assert dock not in all_win and desk not in all_win and dead not in all_win
    assert _DEFAULT is not _TASK_VIEW
    assert _DEFAULT._auto_commit_on_alt_release is True
    assert _TASK_VIEW._auto_commit_on_alt_release is False

    # Thumbnail cache: memory + disk hit/miss, stale prune, mode, invalid ids.
    orig_tmp_base = TMP_BASE
    with tempfile.TemporaryDirectory() as td:
        globals()["TMP_BASE"] = td
        cache_dir = os.path.join(td, _THUMB_CACHE_NAME)
        _THUMB_CACHE.clear()
        cached = os.path.join(td, "thumb_4242.png")
        with open(cached, "wb") as fh:
            fh.write(b"png")
        _THUMB_CACHE[4242] = cached
        assert _thumb_cache_get(4242) == cached
        assert _thumb_cache_get(999999) is None
        assert _thumb_cache_get(0) is None
        assert _thumb_cache_get(-7) is None
        assert _thumb_cache_get(None) is None
        assert _thumb_cache_get("bad") is None

        _THUMB_CACHE[4243] = os.path.join(td, "missing.png")
        assert _thumb_cache_get(4243) is None
        assert 4243 not in _THUMB_CACHE

        src = os.path.join(td, "src.png")
        with open(src, "wb") as fh:
            fh.write(b"png")
        put_path = _thumb_cache_put(4244, src)
        assert put_path and os.path.isfile(put_path)
        assert _thumb_cache_get(4244) == put_path
        assert _thumb_cache_put(0, src) is None
        assert _thumb_cache_put(-1, src) is None
        assert _thumb_cache_put(None, src) is None
        assert (os.stat(cache_dir).st_mode & 0o777) == 0o700

        # Existing cache dir is tightened to 0700.
        os.chmod(cache_dir, 0o755)
        assert _thumb_cache_dir() == cache_dir
        assert (os.stat(cache_dir).st_mode & 0o777) == 0o700

        # Disk fallback survives a lost in-memory map (Qtile reload).
        _THUMB_CACHE.clear()
        assert _thumb_cache_get(4244) == put_path
        assert _THUMB_CACHE.get(4244) == put_path
        assert _thumb_cache_get(4247) is None
        assert 4247 not in _THUMB_CACHE

        # Invalid disk entries (empty/oversize) are rejected and removed.
        empty_disk = os.path.join(cache_dir, "thumb_4248.png")
        with open(empty_disk, "wb"):
            pass
        assert _thumb_cache_get(4248) is None
        assert not os.path.exists(empty_disk)
        huge_disk = os.path.join(cache_dir, "thumb_4249.png")
        with open(huge_disk, "wb") as fh:
            fh.truncate(_THUMB_CACHE_MAX_BYTES + 1)
        assert _thumb_cache_get(4249) is None
        assert not os.path.exists(huge_disk)

        # Stale thumbs, old temp files and symlinks are pruned safely;
        # fresh thumbs and unrelated files are kept.
        old_disk = os.path.join(cache_dir, "thumb_4250.png")
        with open(old_disk, "wb") as fh:
            fh.write(b"old")
        old_time = time.time() - _THUMB_CACHE_MAX_AGE - 60
        os.utime(old_disk, (old_time, old_time))
        _THUMB_CACHE[4250] = old_disk
        old_tmp = os.path.join(cache_dir, "thumb_4251.png.123.tmp")
        with open(old_tmp, "wb") as fh:
            fh.write(b"tmp")
        os.utime(old_tmp, (old_time, old_time))
        link_disk = os.path.join(cache_dir, "thumb_4252.png")
        os.symlink(src, link_disk)
        foreign = os.path.join(cache_dir, "notes.txt")
        with open(foreign, "wb") as fh:
            fh.write(b"keep")
        assert _thumb_cache_prune() >= 3
        assert not os.path.exists(old_disk)
        assert not os.path.exists(old_tmp)
        assert not os.path.lexists(link_disk)
        assert os.path.exists(src)
        assert os.path.exists(put_path)
        assert os.path.exists(foreign)
        assert 4250 not in _THUMB_CACHE

        _THUMB_CACHE[4242] = cached
        a.wid = 4242
        assert (
            _resolve_thumbnail(
                None, a, THUMB_WIDTH, THUMB_HEIGHT, os.path.join(td, "out.png")
            )
            == cached
        )
        a.wid = 0
        assert (
            _resolve_thumbnail(
                None, a, THUMB_WIDTH, THUMB_HEIGHT, os.path.join(td, "out.png")
            )
            is None
        )

        # Failed capture (e.g. minimized window) falls back to the cached image.
        orig_capture = _capture_thumbnail
        fresh = None
        try:
            globals()["_capture_thumbnail"] = lambda *args, **kwargs: False
            a.wid = 4242
            assert (
                _resolve_thumbnail(
                    object(),
                    a,
                    THUMB_WIDTH,
                    THUMB_HEIGHT,
                    os.path.join(td, "out.png"),
                )
                == cached
            )
            a.wid = 0

            # Successful capture is stored in the per-wid cache.
            def fake_capture(dpy, win, max_w, max_h, out_path):
                with open(out_path, "wb") as fh:
                    fh.write(b"fresh")
                return True

            globals()["_capture_thumbnail"] = fake_capture
            a.wid = 4245
            fresh = _resolve_thumbnail(
                object(),
                a,
                THUMB_WIDTH,
                THUMB_HEIGHT,
                os.path.join(td, "fresh.png"),
            )
            assert fresh and fresh != os.path.join(td, "fresh.png")
            assert _thumb_cache_get(4245) == fresh
            a.wid = 0
        finally:
            globals()["_capture_thumbnail"] = orig_capture

        # Disk-cached thumb is reused after reload when capture is skipped.
        _THUMB_CACHE.clear()
        assert fresh
        a.wid = 4245
        assert (
            _resolve_thumbnail(
                None, a, THUMB_WIDTH, THUMB_HEIGHT, os.path.join(td, "out.png")
            )
            == fresh
        )
        a.wid = 0
        _THUMB_CACHE.clear()

    globals()["TMP_BASE"] = orig_tmp_base
    _THUMB_CACHE.clear()

    # Win+Tab task view: static all-window layout, cached preview + icon/glyph
    # fallback, index selection and commit, with Alt+Tab state untouched.
    orig_grid, orig_image, orig_text = PopupGridLayout, PopupImage, PopupText
    orig_xopen, orig_xclose = _xopen, _xclose
    orig_icon = _window_icon
    orig_focus = focus_window
    mru_before = list(_MRU)
    focused = []

    class _Ctl:
        def __init__(self, **kw):
            self.kwargs = kw
            self._highlight = False

    class _Img(_Ctl):
        pass

    class _Txt(_Ctl):
        pass

    class _Grid:
        def __init__(self, qtile, **kw):
            self.qtile = qtile
            self.kwargs = kw
            self.finalized = False
            self._killed = False
            self.shown = None
            self.draws = 0

        def show(self, **kw):
            self.shown = kw

        def draw(self):
            self.draws += 1

        def kill(self):
            self._killed = True

    try:
        globals()["PopupGridLayout"] = _Grid
        globals()["PopupImage"] = _Img
        globals()["PopupText"] = _Txt
        globals()["_xopen"] = lambda: None
        globals()["_xclose"] = lambda dpy: None
        globals()["focus_window"] = lambda qt, w: focused.append(w) or True
        with tempfile.TemporaryDirectory() as td:
            cached = os.path.join(td, "thumb_4242.png")
            with open(cached, "wb") as fh:
                fh.write(b"png")
            icon = os.path.join(td, "icon.png")
            with open(icon, "wb") as fh:
                fh.write(b"png")
            _THUMB_CACHE[4242] = cached
            globals()["_window_icon"] = (
                lambda win: icon if win.name == "b" else None
            )
            a.wid = 4242
            try:
                assert task_view(q) is True
                tv = _TASK_VIEW
                assert tv.is_open and tv.candidates == [cur, a, b, f]
                popup = tv.popup
                kw = popup.kwargs
                assert kw["cols"] == 4 and kw["rows"] == 4, kw
                assert kw["width"] == MARGIN * 2 + 4 * THUMB_WIDTH
                assert kw["height"] == MARGIN * 2 + ITEM_HEIGHT
                assert popup.shown == {"centered": True}
                items = tv._items
                thumb_cur = items[0]["controls"][0]
                thumb_a = items[1]["controls"][0]
                thumb_b = items[2]["controls"][0]
                assert isinstance(thumb_a, _Img)
                assert thumb_a.kwargs["filename"] == cached
                assert isinstance(thumb_b, _Img)
                assert thumb_b.kwargs["filename"] == icon
                assert isinstance(thumb_cur, _Txt)
                assert thumb_cur.kwargs["text"] == ICON_GLYPH

                assert task_view_select(2) is True
                assert tv.index == 2
                for i, item in enumerate(items):
                    assert all(
                        c._highlight is (i == 2) for c in item["controls"]
                    )
                assert task_view_select(-1) is False
                assert task_view_select(4) is False
                assert task_view_select(True) is False
                assert task_view_select("1") is False
                assert tv.index == 2

                assert task_view_commit(q, 1) is True
                assert focused == [a], [w.name for w in focused]
                assert popup._killed and not tv.is_open
                assert _MRU and _MRU[0] is a
                assert _DEFAULT.candidates == [] and not _DEFAULT.is_open
                assert task_view_select(1) is False
            finally:
                a.wid = 0
                task_view_reset()
                _THUMB_CACHE.pop(4242, None)

            # Alt+Tab popup on a two-window desktop lists both windows and
            # starts on the other window so Alt release still switches.
            _MRU[:] = [cur2, other]
            try:
                assert _DEFAULT.show(q2) is True
                sw = _DEFAULT
                assert sw.candidates == [cur2, other], [
                    w.name for w in sw.candidates
                ]
                assert sw.index == 1
                popup_alt = sw.popup
                assert popup_alt.kwargs["cols"] == 2
                assert len(sw._items) == 2
                assert sw._items[0]["win"] is cur2
                assert sw._items[1]["win"] is other
                assert sw.next(q2) is True and sw.index == 0
                assert sw.cancel() is True
                assert popup_alt._killed and not sw.is_open
            finally:
                reset()

            # T80: Win+Alt+Tab unions the active workspace pair, default does not.
            gp1 = FakeGroup("1")
            gp1b = FakeGroup("1b")
            gp2 = FakeGroup("2")
            u = FakeWindow("pair-src", gp1)
            v = FakeWindow("pair-other-screen", gp1b)
            w = FakeWindow("other-workspace", gp2)
            qp = FakeQtile([gp1, gp1b, gp2], u)
            qp.groups_map = {"1": gp1, "1b": gp1b, "2": gp2}
            qp.windows_map = {id(u): u, id(v): v, id(w): w}
            default_got = ordered_candidates(qp, current=u, mru=[u, v, w])
            assert default_got == [u], [x.name for x in default_got]
            pair_got = ordered_candidates(
                qp, current=u, mru=[u, v, w], include_pair=True
            )
            assert pair_got == [u, v], [x.name for x in pair_got]

            # T75c: Alt+Tab follows the monitor under the pointer and falls
            # back to current_screen; Win+Alt+Tab unions all monitor groups.
            class FakePointerScreen:
                def __init__(self, x, width, group):
                    self.x = x
                    self.y = 0
                    self.width = width
                    self.height = 1080
                    self.group = group

            gleft = FakeGroup("leftg")
            gright = FakeGroup("rightg")
            gother = FakeGroup("otherg")
            wl = FakeWindow("left-win", gleft)
            wr = FakeWindow("right-win", gright)
            wo = FakeWindow("other-win", gother)
            sleft = FakePointerScreen(0, 1920, gleft)
            sright = FakePointerScreen(1920, 1440, gright)
            gleft.screen, gright.screen = sleft, sright
            qps = FakeQtile([gleft, gright, gother], wl)
            qps.screens = [sleft, sright]
            qps.current_screen = sleft
            qps.groups_map = {
                "leftg": gleft,
                "rightg": gright,
                "otherg": gother,
            }
            qps.windows_map = {id(wl): wl, id(wr): wr, id(wo): wo}
            orig_pointer_root_xy = _pointer_root_xy
            try:
                globals()["_pointer_root_xy"] = lambda: (2500, 400)
                assert _pointer_screen(qps) is sright
                assert _screen_at_xy(qps, 1919, 10) is sleft
                assert _screen_at_xy(qps, 1920, 10) is sright
                assert _screen_at_xy(qps, 5000, 10) is None
                right_got = ordered_candidates(
                    qps, current=wl, mru=[wl, wr, wo]
                )
                assert right_got == [wr], [x.name for x in right_got]
                union_got = ordered_candidates(
                    qps, current=wl, mru=[wl, wr, wo], all_monitors=True
                )
                assert union_got == [wl, wr], [x.name for x in union_got]
                assert wo not in union_got

                globals()["_pointer_root_xy"] = lambda: None
                assert _pointer_screen(qps) is sleft
                assert ordered_candidates(
                    qps, current=wl, mru=[wl, wr, wo]
                ) == [wl]
                qps.current_screen = sright
                fallback_got = ordered_candidates(
                    qps, current=wl, mru=[wl, wr, wo]
                )
                assert fallback_got == [wr], [x.name for x in fallback_got]
            finally:
                globals()["_pointer_root_xy"] = orig_pointer_root_xy
    finally:
        globals()["PopupGridLayout"] = orig_grid
        globals()["PopupImage"] = orig_image
        globals()["PopupText"] = orig_text
        globals()["_xopen"] = orig_xopen
        globals()["_xclose"] = orig_xclose
        globals()["_window_icon"] = orig_icon
        globals()["focus_window"] = orig_focus
        _MRU[:] = mru_before

    print("switcher self-test: ok")


if __name__ == "__main__":
    _self_test()
