"""Pure logic helpers: monitor union, effective hover scale, pill layout."""


def active_monitor_union(monitors):
    rects = []
    for m in monitors or []:
        if m.get("active") is False:
            continue
        try:
            x = int(m.get("x", 0))
            y = int(m.get("y", 0))
            width = int(m.get("width", 0))
            height = int(m.get("height", 0))
        except (TypeError, ValueError):
            continue
        if width <= 0 or height <= 0:
            continue
        rects.append((x, y, x + width, y + height))
    if not rects:
        return None
    return (
        min(r[0] for r in rects),
        min(r[1] for r in rects),
        max(r[2] for r in rects),
        max(r[3] for r in rects),
    )


def effective_hover_scale(scale, animation_ms=200.0):
    """Effective dock magnification; the configured value is honored (T153b)."""
    try:
        value = float(scale)
    except (TypeError, ValueError):
        value = 1.45
    if value <= 0.0:
        value = 1.0
    return value


def pill_layout(
    length, left_w, center_w, right_w, padding=14, gap=22, inset_x=12,
    height=44, inset_y=4,
):
    length = int(length)
    left_w = int(left_w)
    center_w = int(center_w)
    right_w = int(right_w)
    pad = max(0, int(round(float(padding))))
    gap_min = max(0, int(round(float(gap))))
    inset_x = max(0, int(round(float(inset_x))))
    inset_y = max(0, int(round(float(inset_y))))
    content_w = left_w + center_w + right_w
    max_w = max(1, length - 2 * inset_x)
    imbalance = abs(right_w - left_w)
    desired = max(1, content_w + 2 * pad + 2 * gap_min + imbalance)
    pill_w = min(max_w, desired)
    if content_w + 2 * pad > pill_w:
        pad = max(0, (pill_w - content_w) // 2)
    gap_w = max(0, (pill_w - 2 * pad - content_w) // 2)
    x0 = int(round((float(length) - float(pill_w)) / 2.0))
    x0 = max(inset_x, min(x0, max(0, length - inset_x - pill_w)))
    pill_y = inset_y
    pill_h = max(1, int(height) - 2 * inset_y)
    left_x = x0 + pad
    left_end = left_x + left_w
    center_x = (length - center_w) // 2
    right_x = x0 + pill_w - pad - right_w
    if center_x < left_end + 2 or right_x < center_x + center_w + 2:
        center_x = left_end + gap_w
        right_x = max(center_x + center_w + gap_w, x0 + pill_w - pad - right_w)
    center_end = center_x + center_w
    right_end = right_x + right_w
    if right_end > length:
        right_x = max(center_end, length - right_w)
        right_end = right_x + right_w
    return {
        "length": length,
        "pill_x": x0,
        "pill_y": pill_y,
        "pill_w": pill_w,
        "pill_h": pill_h,
        "inset_x": inset_x,
        "pad": pad,
        "gap": gap_w,
        "left_x": left_x,
        "left_w": left_w,
        "left_end": left_end,
        "center_x": center_x,
        "center_w": center_w,
        "center_end": center_end,
        "right_x": right_x,
        "right_w": right_w,
        "right_end": right_end,
    }
