"""Motion for the cooler face.

Sensor numbers are read all day, so they ease toward the new reading and
retarget if another reading arrives mid-glide. A theme change crossfades.
Nothing decorative loops on the dashboard.

The crossfade uses cubic-bezier(0.23, 1, 0.32, 1) over 250ms. The number
follow settles in about 240ms and is interruptible, which a fixed keyframe
cannot do. Windows "animate controls" off snaps both.
"""

import ctypes
import math
import time

from PIL import Image

CROSSFADE_S = 0.25
# 95% of a jump is covered in about 0.24s.
FOLLOW_TAU_S = 0.08


def animations_enabled() -> bool:
    """True unless Windows has control animations turned off."""
    flag = ctypes.c_int(1)
    ok = ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(flag), 0)
    if not ok:
        return True
    return bool(flag.value)


def ease_out(t: float) -> float:
    """cubic-bezier(0.23, 1, 0.32, 1) solved for y at time t."""
    t = 0.0 if t < 0 else 1.0 if t > 1 else t
    guess = t
    for _ in range(6):
        x = _bezier(guess, 0.23, 0.32)
        slope = _bezier_slope(guess, 0.23, 0.32)
        if abs(slope) < 1e-5:
            break
        guess = min(1.0, max(0.0, guess - (x - t) / slope))
    return _bezier(guess, 1.0, 1.0)


def _bezier(t: float, p1: float, p2: float) -> float:
    u = 1.0 - t
    return 3 * u * u * t * p1 + 3 * u * t * t * p2 + t * t * t


def _bezier_slope(t: float, p1: float, p2: float) -> float:
    u = 1.0 - t
    return 3 * u * u * p1 + 6 * u * t * (p2 - p1) + 3 * t * t * (1 - p2)


class Follow:
    """Chase a sensor. The first sample snaps. Later samples ease."""

    def __init__(self) -> None:
        self.value = 0.0
        self.ready = False

    def step(self, target: float, dt: float, reduce: bool) -> float:
        if not self.ready or reduce:
            self.value = target
            self.ready = True
            return self.value
        weight = 1.0 - math.exp(-max(0.0, dt) / FOLLOW_TAU_S)
        self.value += (target - self.value) * weight
        return self.value


class Motion:
    def __init__(self) -> None:
        self._follows: dict[str, Follow] = {}

    def pull(self, key: str, target: float | None, dt: float, reduce: bool) -> float | None:
        if target is None:
            follower = self._follows.get(key)
            return follower.value if follower and follower.ready else None
        follower = self._follows.setdefault(key, Follow())
        return follower.step(float(target), dt, reduce)


class Crossfade:
    def __init__(self) -> None:
        self._previous: Image.Image | None = None
        self._started = 0.0

    def begin(self, previous: Image.Image | None, reduce: bool) -> None:
        if reduce or previous is None:
            self._previous = None
            return
        self._previous = previous.copy()
        self._started = time.monotonic()

    def apply(self, current: Image.Image) -> Image.Image:
        previous = self._previous
        if previous is None:
            return current
        elapsed = time.monotonic() - self._started
        if elapsed >= CROSSFADE_S:
            self._previous = None
            return current
        amount = ease_out(elapsed / CROSSFADE_S)
        return Image.blend(previous, current, amount)
