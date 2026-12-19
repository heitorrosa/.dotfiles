"""Frame-driven tween helper for Qtile widget animations (ANIMATION.md §4.1).

Pure Python: no Qtile imports, so it is unit-testable headless. The owning
widget keeps its existing poll timer and drives the tween with monotonic
milliseconds: ``start(now_ms)`` once, then ``step(now_ms)`` per frame. The
widget decides what to do with the eased 0..1 value; this module never draws.
"""

import logging
import time

logger = logging.getLogger(__name__)

# Global duration multiplier, set from config.py at startup. 0 jumps to the
# end state on the first step, so animations can be disabled from one place.
ANIMATION_SCALE = 1.0


def _clamp01(value):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return 0.0
    if value < 0.0:
        return 0.0
    if value > 1.0:
        return 1.0
    return value


def monotonic_ms():
    """The monotonic clock in milliseconds, for start()/step() callers."""
    return time.monotonic() * 1000.0


def ease_out_cubic(t):
    """Decelerate: fast start, long settle (1 - (1-t)^3)."""
    t = _clamp01(t)
    return 1.0 - (1.0 - t) ** 3


def ease_in_quad(t):
    """Accelerate: slow start, quick leave (t*t)."""
    t = _clamp01(t)
    return t * t


class Tween:
    """One eased 0..1 animation on an injected millisecond clock.

    ``duration_ms`` is multiplied by ANIMATION_SCALE in start(). A tween is
    one-shot: start() is idempotent, and step() returns False once it ends.
    """

    def __init__(self, duration_ms, on_frame, on_done=None, delay_ms=0.0,
                 easing=ease_out_cubic):
        self.duration_ms = max(0.0, float(duration_ms))
        self.delay_ms = max(0.0, float(delay_ms))
        self.easing = easing
        self.on_frame = on_frame
        self.on_done = on_done
        self.start_ms = None
        self._effective_ms = 0.0
        self._direction = 1
        self._running = False
        self._done = False
        self._now_ms = None

    @property
    def running(self):
        return self._running

    def start(self, now_ms):
        """Begin at now_ms; ignored while already running or done."""
        if self._running or self._done:
            return self
        self.start_ms = float(now_ms)
        self._now_ms = self.start_ms
        self._effective_ms = self.duration_ms * max(0.0, float(ANIMATION_SCALE))
        self._direction = 1
        self._running = True
        return self

    def _progress(self, now_ms):
        if self._effective_ms <= 0.0:
            return 1.0
        elapsed = now_ms - self.start_ms - self.delay_ms
        return min(max(elapsed / self._effective_ms, 0.0), 1.0)

    def step(self, now_ms):
        """Advance to now_ms: True while running, on_done once at the end."""
        if not self._running:
            return False
        self._now_ms = float(now_ms)
        progress = self._progress(self._now_ms)
        fraction = progress if self._direction > 0 else 1.0 - progress
        if not self._deliver(fraction):
            return False
        if progress >= 1.0:
            self._finish()
            return False
        return True

    def cancel(self):
        """Stop without calling on_done."""
        self._running = False
        return self

    def reverse(self):
        """Continue from the current value in the opposite direction.

        Elapsed and remaining time are mirrored, so the value retraces at the
        same rate with no jump: reversed at t=0.5 it completes in the half of
        the duration that was still remaining.
        """
        if not self._running:
            return False
        now = self._now_ms if self._now_ms is not None else self.start_ms
        progress = self._progress(now)
        self._direction = -self._direction
        if self._effective_ms > 0.0:
            self.start_ms = now - self.delay_ms - (1.0 - progress) * self._effective_ms
        return True

    def _deliver(self, fraction):
        try:
            self.on_frame(self.easing(fraction))
        except Exception:
            logger.exception("tween frame callback failed; cancelling")
            self.cancel()
            return False
        return True

    def _finish(self):
        self._running = False
        self._done = True
        if self.on_done is None:
            return
        try:
            self.on_done()
        except Exception:
            logger.exception("tween done callback failed")
