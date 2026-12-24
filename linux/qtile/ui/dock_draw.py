"""Pure rendering for the dock widget.

Owns the dock's painting layer: rounded-rect paths, pill and item
backgrounds, active/running indicators, icon-surface drawing with
aspect-preserving fit, centred text, volume/label glyphs, hover control
circles and the colour helpers. Everything takes explicit context, geometry,
colour and data arguments; the widget lifecycle, item collection, LRU
surface cache, hover animation and event/action wiring stay in dock.py, which
this module never imports.
"""
from __future__ import annotations

import logging
import math

from .previews import _safe_getattr

try:
    from libqtile.log_utils import logger
except Exception:  # pragma: no cover - standalone use
    logger = logging.getLogger("dock_draw")

try:
    from libqtile.utils import rgb as _libqtile_rgb
except Exception:  # pragma: no cover - standalone use
    _libqtile_rgb = None

try:
    import cairocffi
    import cairocffi.pixbuf  # noqa: F401
except Exception:  # pragma: no cover - optional dependency
    cairocffi = None


PALETTE = {"CONTROLS_BG": "#1a1714ee"}


def configure(palette=None, loaded=None):
    """Apply the wallpaper palette; controls keep the warm fallback unthemed."""
    if not palette:
        return
    if loaded is None:
        loaded = True
    if loaded and "BG" in palette:
        bg = palette["BG"]
        PALETTE["CONTROLS_BG"] = bg + "ee" if len(bg) == 7 else bg
    PALETTE.update(palette)


# ---------------------------------------------------------------------------
# Pure geometry, colour and icon helpers
# ---------------------------------------------------------------------------

def fit_icon_rect(src_w, src_h, size):
    """Largest aspect-preserving centred rect (x, y, w, h) inside a size box."""
    try:
        sw = float(src_w)
        sh = float(src_h)
        box = float(size)
    except (TypeError, ValueError):
        return (0.0, 0.0, 0.0, 0.0)
    if sw <= 0.0 or sh <= 0.0 or box <= 0.0:
        return (0.0, 0.0, 0.0, 0.0)
    scale = min(box / sw, box / sh)
    w = sw * scale
    h = sh * scale
    return ((box - w) / 2.0, (box - h) / 2.0, w, h)


def fit_icon_px(src_w, src_h, px):
    """Aspect-preserving raster size for an icon decoded into a px box."""
    try:
        box = max(1, int(px))
    except (TypeError, ValueError):
        box = 1
    _x, _y, w, h = fit_icon_rect(src_w, src_h, box)
    return max(1, int(round(w))), max(1, int(round(h)))


def colour_opaque(colour):
    """True when a colour string is fully opaque (unknown formats count as opaque)."""
    try:
        return _libqtile_rgb(colour)[3] >= 0.999
    except Exception:
        return True


def clear_colour(clear_color, background, bar, user_config=None):
    """Colour to clear the drawer with; the bar background wins when opaque."""
    user_config = user_config or {}
    if user_config.get("clear_color"):
        return clear_color
    if user_config.get("background"):
        return background
    if bar is None:
        return clear_color
    bar_bg = _safe_getattr(bar, "background", None)
    opacity = _safe_getattr(bar, "opacity", 1.0)
    try:
        opacity_value = float(opacity)
    except Exception:
        opacity_value = 1.0
    if bar_bg and opacity_value >= 0.999 and colour_opaque(bar_bg):
        return bar_bg
    return clear_color


def rounded_rect(ctx, x, y, width, height, radius):
    """Add a rounded rectangle to the current cairo path."""
    radius = max(0.0, min(float(radius), width / 2.0, height / 2.0))
    ctx.new_sub_path()
    if radius <= 0:
        ctx.rectangle(x, y, width, height)
        return
    ctx.arc(x + width - radius, y + radius, radius, -math.pi / 2.0, 0.0)
    ctx.arc(x + width - radius, y + height - radius, radius, 0.0, math.pi / 2.0)
    ctx.arc(x + radius, y + height - radius, radius, math.pi / 2.0, math.pi)
    ctx.arc(x + radius, y + radius, radius, math.pi, 3.0 * math.pi / 2.0)
    ctx.close_path()


def paint_pill(drawer, ctx, x, y, width, height, radius,
               background, border, border_width):
    """Fill and stroke a rounded pill; a no-op for empty dimensions."""
    if width <= 0 or height <= 0:
        return
    if background:
        ctx.new_path()
        rounded_rect(ctx, x, y, width, height, radius)
        drawer.set_source_rgb(background)
        ctx.fill()
    border_width = float(border_width or 0)
    if border_width > 0 and border:
        inset = border_width / 2.0
        ctx.new_path()
        rounded_rect(
            ctx, x + inset, y + inset, width - border_width, height - border_width,
            max(0.0, float(radius) - inset),
        )
        drawer.set_source_rgb(border)
        ctx.set_line_width(border_width)
        ctx.stroke()


def icon_size(height, pill_margin, configured):
    """Icon edge length that fits the pill, clamped to a sane minimum."""
    height = float(height or 0)
    available = height - 2.0 * float(pill_margin) - 6.0
    size = float(configured)
    if available > 4.0:
        size = min(size, available)
    return max(6.0, size)


def decode_icon_surface(data, px):
    """Decode image bytes into a cairo surface fitted to a px box (or None)."""
    if cairocffi is None:
        return None
    width = height = int(px)
    pixbuf_decode = getattr(cairocffi.pixbuf, "decode_to_pixbuf", None)
    if pixbuf_decode is not None:
        try:
            pixbuf, _fmt = pixbuf_decode(data)
            width, height = fit_icon_px(pixbuf.get_width(), pixbuf.get_height(), int(px))
        except Exception:
            width = height = int(px)
    result = cairocffi.pixbuf.decode_to_image_surface(data, width, height)
    return result[0] if isinstance(result, tuple) else result


def draw_surface(drawer, surface, cx, cy, size):
    """Paint an icon surface centred on (cx, cy); False when nothing was drawn."""
    if cairocffi is None or surface is None or size <= 0:
        return False
    try:
        sw = float(surface.get_width())
        sh = float(surface.get_height())
    except Exception:
        return False
    if sw <= 0 or sh <= 0:
        return False
    ctx = drawer.ctx
    try:
        x, y, w, h = fit_icon_rect(sw, sh, size)
        if w <= 0.0 or h <= 0.0:
            return False
        pattern = cairocffi.SurfacePattern(surface)
        pattern.set_filter(cairocffi.FILTER_BEST)
        matrix = cairocffi.Matrix()
        matrix.scale(sw / w, sh / h)
        pattern.set_matrix(matrix)
        ctx.save()
        ctx.translate(cx - size / 2.0 + x, cy - size / 2.0 + y)
        ctx.set_source(pattern)
        ctx.rectangle(0.0, 0.0, w, h)
        ctx.fill()
        ctx.restore()
        return True
    except Exception:
        logger.debug("DockWidget: icon surface draw failed", exc_info=True)
        try:
            ctx.restore()
        except Exception:
            pass
        return False


def draw_text_centered(drawer, text, cx, cy, size, colour, font):
    """Draw text centred on (cx, cy), finalizing the layout."""
    if not text:
        return
    layout = None
    try:
        layout = drawer.textlayout(
            text,
            colour,
            font,
            max(1, int(round(size))),
            None,
            wrap=False,
        )
        width = layout.width
        height = layout.height
        layout.draw(cx - width / 2.0, cy - height / 2.0)
    except Exception:
        logger.debug("DockWidget: text draw failed for %r", text, exc_info=True)
    finally:
        if layout is not None:
            try:
                layout.finalize()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Frame painter
# ---------------------------------------------------------------------------

class DockPainter:
    """Paints one dock frame from explicit context; never reads the widget."""

    def __init__(
        self,
        drawer,
        *,
        width,
        height,
        font,
        pill_margin,
        pill_radius,
        pill_background,
        pill_border,
        pill_border_width,
        foreground,
        foreground_dim,
        accent,
        danger,
        icon_size,
        show_labels,
        label_size,
        muted=False,
        controls_background=None,
    ):
        self.drawer = drawer
        self.width = float(width)
        self.height = float(height)
        self.font = font
        self.pill_margin = float(pill_margin)
        self.pill_radius = float(pill_radius)
        self.pill_background = pill_background
        self.pill_border = pill_border
        self.pill_border_width = float(pill_border_width or 0)
        self.foreground = foreground
        self.foreground_dim = foreground_dim
        self.accent = accent
        self.danger = danger
        self.icon_size = float(icon_size)
        self.show_labels = show_labels
        self.label_size = float(label_size)
        self.muted = muted
        self.controls_background = controls_background or PALETTE["CONTROLS_BG"]

    def draw_pill(self):
        margin = self.pill_margin
        width = self.width - 2.0 * margin
        height = self.height - 2.0 * margin
        if width <= 0 or height <= 0:
            return
        try:
            paint_pill(
                self.drawer, self.drawer.ctx, margin, margin, width, height,
                self.pill_radius, self.pill_background, self.pill_border,
                self.pill_border_width,
            )
        except Exception:
            logger.debug("DockWidget: pill draw failed", exc_info=True)

    def draw_item_background(self, slot, colour):
        if not colour:
            return
        width = float(slot["w"]) + 2.0
        x = float(slot["cx"]) - width / 2.0
        y = float(slot["y"]) + 2.0
        height = max(1.0, float(slot["h"]) - 4.0)
        ctx = self.drawer.ctx
        try:
            ctx.new_path()
            rounded_rect(ctx, x, y, width, height, height / 2.0)
            self.drawer.set_source_rgb(colour)
            ctx.fill()
        except Exception:
            logger.debug("DockWidget: item background failed", exc_info=True)

    def draw_indicator(self, slot, active, running):
        if not running and not active:
            return
        ctx = self.drawer.ctx
        cx = float(slot["cx"])
        # V5: a 2 px accent underline for the active/focused item and a short
        # dim underline for running but unfocused windows (no dot markers).
        height = 2.0
        y = float(slot["y"]) + float(slot["h"]) - 2.6
        if active:
            width = min(21.0, max(14.0, float(slot["w"]) * 0.5))
            width = min(width, max(4.0, float(slot["w"]) - 12.0))
            colour = self.accent
        else:
            width = 6.0
            colour = self.foreground_dim
        x = cx - width / 2.0
        try:
            ctx.new_path()
            rounded_rect(ctx, x, y, width, height, height / 2.0)
            self.drawer.set_source_rgb(colour)
            ctx.fill()
        except Exception:
            logger.debug("DockWidget: indicator draw failed", exc_info=True)

    def draw_volume(self, slot, glyph, scale):
        colour = self.foreground if not self.muted else self.foreground_dim
        glyph_factor = 0.82 if len(glyph) <= 1 else 0.34
        glyph_size = self.icon_size * scale * glyph_factor
        draw_text_centered(
            self.drawer,
            glyph,
            float(slot["cx"]),
            float(slot["cy"]),
            glyph_size,
            colour,
            self.font,
        )

    def draw_label(self, slot, name):
        if not self.show_labels or not name:
            return
        size = max(6.0, self.label_size)
        y = self.height - self.pill_margin - size * 0.55
        draw_text_centered(self.drawer, name, slot["cx"], y, size, self.foreground_dim, self.font)

    def draw_surface(self, surface, cx, cy, size):
        return draw_surface(self.drawer, surface, cx, cy, size)

    def draw_text(self, text, cx, cy, size, colour):
        draw_text_centered(self.drawer, text, cx, cy, size, colour, self.font)

    def draw_controls(self, buttons):
        ctx = self.drawer.ctx
        for _action, bx, by, bw, bh, glyph, colour in buttons:
            cx = bx + bw / 2.0
            cy = by + bh / 2.0
            radius = min(bw, bh) / 2.0
            try:
                ctx.new_path()
                ctx.arc(cx, cy, radius, 0.0, 2.0 * math.pi)
                ctx.close_path()
                self.drawer.set_source_rgb(self.controls_background)
                ctx.fill_preserve()
                self.drawer.set_source_rgb(self.pill_border or self.foreground_dim)
                ctx.set_line_width(1.0)
                ctx.stroke()
            except Exception:
                logger.debug("DockWidget: control circle failed", exc_info=True)
            draw_text_centered(
                self.drawer, glyph, cx, cy - 0.5, max(7.0, radius * 1.15), colour, self.font
            )
