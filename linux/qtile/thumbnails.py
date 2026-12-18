"""X11 thumbnail capture and the shared in-RAM thumbnail cache.

Used by the Alt+Tab/task-view switcher and by the dock hover preview: one
bounded in-RAM cache of PNG bytes keyed by window id, plus XComposite/XGetImage
capture scaled through cairocffi.

Dependencies: libqtile, cairocffi (bundled with Qtile), ctypes +
libX11/libXcomposite (system). No python-xlib, Pillow, PyQt, xdotool or
ImageMagick are required.
"""

from __future__ import annotations

import contextlib
import ctypes
import ctypes.util
import os
import stat
import tempfile
import time

from libqtile.log_utils import logger

try:
    import cairocffi
except Exception:  # pragma: no cover
    cairocffi = None

TMP_BASE = "/tmp/opencode"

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


def _x_keysym_to_keycode(dpy, keysym):
    """Return the keycode bound to keysym on dpy, or 0 when unavailable."""
    if dpy is None or _X11 is None:
        return 0
    try:
        return int(_X11.XKeysymToKeycode(dpy, keysym))
    except Exception:
        return 0


def _x_query_keymap(dpy):
    """Return XQueryKeymap's 32-byte pressed-key bitset for dpy, or None."""
    if dpy is None or _X11 is None:
        return None
    try:
        keymap = (ctypes.c_ubyte * 32)()
        if not _X11.XQueryKeymap(dpy, keymap):
            return None
        return bytes(keymap)
    except Exception:
        return None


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
_THUMB_CACHE_NAME = "qtile-switcher-cache"  # legacy disk cache, deleted once
_THUMB_CACHE_MAX_BYTES = 16 * 1024 * 1024
_THUMB_CACHE_MAX_AGE = 7 * 24 * 60 * 60
_THUMB_CACHE_FRESH_SECONDS = 2.0
_THUMB_CACHE_PRUNE_INTERVAL = 300.0
_THUMB_CAPTURE_BUDGET = 0.15
_THUMB_LAST_PRUNE = [None]
_THUMB_DISK_CLEANED = [False]


def _cacheable_wid(wid):
    return isinstance(wid, int) and not isinstance(wid, bool) and wid > 0


def _thumb_cache_total():
    return sum(entry["size"] for entry in _THUMB_CACHE.values())


def _thumb_cache_prune(now=None, max_age=_THUMB_CACHE_MAX_AGE):
    """Drop stale entries, then evict least-recently-used ones to the RAM cap."""
    _THUMB_LAST_PRUNE[0] = time.monotonic()
    current = time.time() if now is None else now
    removed = 0
    for wid, entry in list(_THUMB_CACHE.items()):
        if current - entry["stamp"] > max_age:
            _THUMB_CACHE.pop(wid, None)
            removed += 1
    total = _thumb_cache_total()
    if total > _THUMB_CACHE_MAX_BYTES:
        for wid, entry in sorted(
            _THUMB_CACHE.items(), key=lambda item: item[1]["last"]
        ):
            if total <= _THUMB_CACHE_MAX_BYTES:
                break
            _THUMB_CACHE.pop(wid, None)
            total -= entry["size"]
            removed += 1
    return removed


def _maybe_thumb_cache_prune():
    now = time.monotonic()
    last = _THUMB_LAST_PRUNE[0]
    if last is not None and now - last < _THUMB_CACHE_PRUNE_INTERVAL:
        return 0
    return _thumb_cache_prune()


def _thumb_cache_get(wid, max_age=None):
    """Return the cached PNG bytes for wid, or None (touches LRU order)."""
    if not _cacheable_wid(wid):
        return None
    entry = _THUMB_CACHE.get(wid)
    if entry is None:
        return None
    if max_age is not None and time.time() - entry["stamp"] > max_age:
        return None
    entry["last"] = time.monotonic()
    return entry["data"]


def _thumb_cache_put(wid, data):
    """Store PNG bytes in RAM; returns the stored bytes or None."""
    if not _cacheable_wid(wid) or not data:
        return None
    try:
        data = bytes(data)
    except Exception:
        return None
    if len(data) > _THUMB_CACHE_MAX_BYTES:
        return None
    _THUMB_CACHE[wid] = {
        "data": data,
        "stamp": time.time(),
        "last": time.monotonic(),
        "size": len(data),
    }
    if _thumb_cache_total() > _THUMB_CACHE_MAX_BYTES:
        _thumb_cache_prune()
    else:
        _maybe_thumb_cache_prune()
    return data


def _thumb_cache_materialize(data, out_path):
    """Write cached PNG bytes to out_path for PopupImage(filename=...)."""
    if not data or not out_path:
        return False
    try:
        with open(out_path, "wb") as fh:
            fh.write(data)
    except Exception:
        return False
    return True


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


def _thumb_cache_cleanup_disk():
    """Delete the pre-T120 on-disk thumbnail cache once per process."""
    if _THUMB_DISK_CLEANED[0]:
        return 0
    _THUMB_DISK_CLEANED[0] = True
    base = TMP_BASE if os.path.isdir(TMP_BASE) else tempfile.gettempdir()
    cache_dir = os.path.join(base, _THUMB_CACHE_NAME)
    removed = 0
    try:
        if os.path.islink(cache_dir) or not os.path.isdir(cache_dir):
            return 0
        st = os.lstat(cache_dir)
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid():
            return 0
        with os.scandir(cache_dir) as entries:
            for entry in entries:
                if not (
                    _thumb_cache_name(entry.name)
                    or _thumb_cache_tmp_name(entry.name)
                ):
                    continue
                try:
                    os.unlink(entry.path)
                except Exception:
                    continue
                removed += 1
        with os.scandir(cache_dir) as entries:
            empty = next(entries, None) is None
        if empty:
            with contextlib.suppress(Exception):
                os.rmdir(cache_dir)
    except Exception:
        return removed
    return removed


def _resolve_thumbnail(dpy, win, max_w, max_h, out_path, deadline=None):
    """Present win's thumbnail synchronously, never leaving an empty box.

    A fresh in-RAM thumbnail is written to out_path immediately; otherwise the
    window is captured only while the optional monotonic ``deadline`` allows.
    On capture failure or timeout the last-good (stale) thumbnail is shown; the
    caller falls back to an icon/glyph when None is returned.
    """
    wid = _wid_of(win)
    fresh = _thumb_cache_get(wid, max_age=_THUMB_CACHE_FRESH_SECONDS)
    if fresh and _thumb_cache_materialize(fresh, out_path):
        return out_path
    if dpy is not None and (deadline is None or time.monotonic() < deadline):
        if _capture_thumbnail(dpy, win, max_w, max_h, out_path):
            try:
                with open(out_path, "rb") as fh:
                    captured = fh.read()
            except Exception:
                captured = None
            if captured:
                _thumb_cache_put(wid, captured)
            return out_path
    stale = _thumb_cache_get(wid)
    if stale and _thumb_cache_materialize(stale, out_path):
        return out_path
    return None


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
# Offline self-check (no X required)


def _self_test():
    # Thumbnail cache is memory-only: hit/miss, staleness, RAM cap, bounded
    # capture, materialize and one-shot legacy disk cleanup.
    class _FakeWindow:
        wid = 0

    a = _FakeWindow()
    orig_tmp_base = TMP_BASE
    orig_disk_cleaned = _THUMB_DISK_CLEANED[0]
    _THUMB_DISK_CLEANED[0] = True  # never touch the live cache from tests
    with tempfile.TemporaryDirectory() as td:
        globals()["TMP_BASE"] = td
        _THUMB_CACHE.clear()
        assert _thumb_cache_get(4242) is None
        assert _thumb_cache_get(0) is None
        assert _thumb_cache_get(-7) is None
        assert _thumb_cache_get(None) is None
        assert _thumb_cache_get("bad") is None

        assert _thumb_cache_put(4242, b"png") == b"png"
        assert _thumb_cache_get(4242) == b"png"
        assert _thumb_cache_put(0, b"png") is None
        assert _thumb_cache_put(-1, b"png") is None
        assert _thumb_cache_put(None, b"png") is None
        assert _thumb_cache_put(4243, b"") is None
        assert not os.path.exists(os.path.join(td, _THUMB_CACHE_NAME))

        out = os.path.join(td, "out.png")
        assert _thumb_cache_materialize(b"png", out) is True
        with open(out, "rb") as fh:
            assert fh.read() == b"png"
        assert _thumb_cache_materialize(None, out) is False
        assert _thumb_cache_materialize(b"png", None) is False
        assert (
            _thumb_cache_materialize(b"png", os.path.join(td, "no", "dir.png"))
            is False
        )

        # Age pruning and the RAM cap both work in memory.
        _THUMB_CACHE[4244] = {
            "data": b"old",
            "stamp": time.time() - _THUMB_CACHE_MAX_AGE - 60,
            "last": time.monotonic(),
            "size": 3,
        }
        assert _thumb_cache_get(4244, max_age=_THUMB_CACHE_FRESH_SECONDS) is None
        assert _thumb_cache_get(4244) == b"old"
        assert _thumb_cache_prune() >= 1
        assert 4244 not in _THUMB_CACHE
        orig_max = _THUMB_CACHE_MAX_BYTES
        try:
            globals()["_THUMB_CACHE_MAX_BYTES"] = 10
            _THUMB_CACHE.clear()
            _thumb_cache_put(5001, b"aaaa")
            _thumb_cache_put(5002, b"bbbb")
            _thumb_cache_put(5003, b"cccc")
            assert set(_THUMB_CACHE) == {5002, 5003}, sorted(_THUMB_CACHE)
            assert _thumb_cache_total() <= 10
            assert _thumb_cache_put(5004, b"x" * 11) is None
        finally:
            globals()["_THUMB_CACHE_MAX_BYTES"] = orig_max
        _THUMB_CACHE.clear()

        # Resolve presents synchronously: memory hits never capture, cold
        # captures are cached, stale entries refresh, failures keep last-good
        # and an expired deadline skips capture without leaving an empty box.
        calls = []

        def counting_capture(dpy, win, max_w, max_h, out_path):
            calls.append(out_path)
            with open(out_path, "wb") as fh:
                fh.write(b"new")
            return True

        orig_capture = _capture_thumbnail
        try:
            globals()["_capture_thumbnail"] = counting_capture
            a.wid = 4300
            assert _thumb_cache_put(4300, b"cached") == b"cached"
            first_out = os.path.join(td, "first.png")
            assert (
                _resolve_thumbnail(object(), a, 220, 132, first_out)
                == first_out
            )
            assert calls == []
            with open(first_out, "rb") as fh:
                assert fh.read() == b"cached"

            _THUMB_CACHE.clear()
            fresh_out = os.path.join(td, "fresh.png")
            first = _resolve_thumbnail(
                object(), a, 220, 132, fresh_out
            )
            assert first == fresh_out and len(calls) == 1
            assert _thumb_cache_get(4300) == b"new"
            second_out = os.path.join(td, "second.png")
            assert (
                _resolve_thumbnail(object(), a, 220, 132, second_out)
                == second_out
            )
            assert len(calls) == 1

            _THUMB_CACHE[4300]["stamp"] = (
                time.time() - _THUMB_CACHE_FRESH_SECONDS - 1
            )
            assert (
                _resolve_thumbnail(object(), a, 220, 132, fresh_out)
                == fresh_out
            )
            assert len(calls) == 2

            _THUMB_CACHE[4300]["stamp"] = (
                time.time() - _THUMB_CACHE_FRESH_SECONDS - 1
            )
            globals()["_capture_thumbnail"] = lambda *args, **kwargs: False
            assert (
                _resolve_thumbnail(object(), a, 220, 132, fresh_out)
                == fresh_out
            )
            with open(fresh_out, "rb") as fh:
                assert fh.read() == b"new"

            globals()["_capture_thumbnail"] = counting_capture
            calls.clear()
            _THUMB_CACHE[4300]["stamp"] = (
                time.time() - _THUMB_CACHE_FRESH_SECONDS - 1
            )
            assert (
                _resolve_thumbnail(
                    object(),
                    a,
                    220,
                    132,
                    fresh_out,
                    deadline=time.monotonic() - 1,
                )
                == fresh_out
            )
            assert calls == []
            a.wid = 0
        finally:
            globals()["_capture_thumbnail"] = orig_capture
        _THUMB_CACHE.clear()

        # The legacy disk cache is deleted once, without following symlinks.
        legacy = os.path.join(td, _THUMB_CACHE_NAME)
        os.makedirs(legacy, mode=0o700)
        for name, payload in (
            ("thumb_7.png", b"png"),
            ("thumb_7.png.123.tmp", b"tmp"),
        ):
            with open(os.path.join(legacy, name), "wb") as fh:
                fh.write(payload)
        foreign = os.path.join(legacy, "notes.txt")
        with open(foreign, "wb") as fh:
            fh.write(b"keep")
        _THUMB_DISK_CLEANED[0] = False
        assert _thumb_cache_cleanup_disk() == 2
        assert os.path.exists(foreign)
        assert not os.path.exists(os.path.join(legacy, "thumb_7.png"))
        assert not os.path.exists(os.path.join(legacy, "thumb_7.png.123.tmp"))
        assert _thumb_cache_cleanup_disk() == 0
        _THUMB_DISK_CLEANED[0] = True

    globals()["TMP_BASE"] = orig_tmp_base
    _THUMB_CACHE.clear()

    _THUMB_DISK_CLEANED[0] = orig_disk_cleaned
    print("thumbnails self-test: ok")


if __name__ == "__main__":
    _self_test()
