from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass

import numpy as np

from handbridge.config import CursorConfig, EmgConfig, GestureConfig
from handbridge.errors import ConfigError
from handbridge.inputs import InputFrame, Intent

SCROLL_SHIFT = 1.5


@dataclass(frozen=True)
class EmgEvent:
    name: str
    t_ms: float


def sigmoid(x: np.ndarray) -> np.ndarray:
    return np.asarray(1.0 / (1.0 + np.exp(-x)))


class EventDecoder:
    def __init__(
        self,
        names: Sequence[str],
        threshold: float,
        debounce_ms: float,
        releases: Collection[str] = (),
    ) -> None:
        self.names = tuple(names)
        self.threshold = threshold
        self.debounce_ms = debounce_ms
        self.releases = frozenset(releases)
        self.latest = np.zeros(len(self.names))
        self._above = np.zeros(len(self.names), dtype=bool)
        self._last: EmgEvent | None = None

    def update(self, logits: np.ndarray, times_ms: Sequence[float]) -> list[EmgEvent]:
        probs = sigmoid(np.asarray(logits, dtype=float))
        events: list[EmgEvent] = []
        for row, t in zip(probs, times_ms, strict=True):
            above = row >= self.threshold
            for g in np.flatnonzero(above & ~self._above):
                event = EmgEvent(self.names[g], float(t))
                if self._keeps(event):
                    self._last = event
                    events.append(event)
            self._above = above
        if len(probs):
            self.latest = probs[-1]
        return events

    def _keeps(self, event: EmgEvent) -> bool:
        last = self._last
        if last is None or event.t_ms - last.t_ms >= self.debounce_ms:
            return True
        is_release, was_release = event.name in self.releases, last.name in self.releases
        if not is_release and not was_release:
            return False
        return not (is_release and event.name == last.name)


class EmgMapper:
    def __init__(self, gesture: GestureConfig, cursor: CursorConfig, emg: EmgConfig) -> None:
        self.shift = SCROLL_SHIFT / gesture.scroll_gain
        if self.shift < gesture.scroll_dead_zone:
            raise ConfigError(
                "EMG scroll needs gesture.scroll_dead_zone below "
                f"{SCROLL_SHIFT} / gesture.scroll_gain = {self.shift:.4f}"
            )
        self.emg = emg
        self.margin = cursor.margin
        self.hold_ticks = gesture.enter_frames
        self.x = 0.5
        self.y = 0.5
        self.left_down = False
        self.left_ticks = self.hold_ticks
        self.right_down = False
        self.right_ticks = self.hold_ticks
        self.scroll_dir = 0
        self.scroll_ticks = 0

    def update(self, events: Sequence[EmgEvent], t_ms: int) -> InputFrame:
        e = self.emg
        toggle = False
        for event in events:
            name = event.name
            if name == e.left_press:
                self.left_down, self.left_ticks = True, 0
            elif name == e.left_release:
                self.left_down = False
            elif name == e.right_press:
                self.right_down, self.right_ticks = True, 0
            elif name == e.right_release:
                self.right_down = False
            elif name in (e.scroll_up, e.scroll_down):
                self.scroll_dir = 1 if name == e.scroll_up else -1
                self.scroll_ticks = 0
            elif name == e.pointer_left:
                self.x = max(0.0, self.x - e.pointer_step)
            elif name == e.pointer_right:
                self.x = min(1.0, self.x + e.pointer_step)
            elif name == e.pause:
                toggle = not toggle
        return InputFrame(
            intent=self._intent(),
            pointer=(self.margin + self.x * (1.0 - 2.0 * self.margin), 0.5),
            scroll_y=self.y,
            t_ms=t_ms,
            toggle_pause=toggle,
        )

    def _intent(self) -> Intent:
        if self.left_down or self.left_ticks < self.hold_ticks:
            self.left_ticks += 1
            return Intent.LEFT_PINCH
        if self.right_down or self.right_ticks < self.hold_ticks:
            self.right_ticks += 1
            return Intent.RIGHT_PINCH
        if self.scroll_dir:
            self.scroll_ticks += 1
            if self.scroll_ticks > self.hold_ticks:
                self.y -= self.scroll_dir * self.shift
                self.scroll_dir = 0
            return Intent.SCROLL
        return Intent.POINT
