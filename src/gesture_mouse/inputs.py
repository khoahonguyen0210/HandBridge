from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Protocol

import numpy as np

if TYPE_CHECKING:
    from gesture_mouse.gesture_recognizer import GestureState
    from gesture_mouse.metrics import Recorder


class Intent(Enum):
    NONE = "none"
    POINT = "point"
    LEFT_PINCH = "left_pinch"
    RIGHT_PINCH = "right_pinch"
    SCROLL = "scroll"
    UNSURE = "unsure"


@dataclass(frozen=True)
class InputFrame:
    intent: Intent
    pointer: tuple[float, float] | None
    scroll_y: float | None
    t_ms: int
    debug: dict[str, float] = field(default_factory=dict)
    toggle_pause: bool = False


@dataclass(frozen=True)
class HandObservation:
    landmarks: np.ndarray
    handedness: str | None = None
    score: float | None = None


@dataclass(frozen=True)
class Tick:
    image: np.ndarray
    frame: InputFrame | None
    t_ms: int
    hand: HandObservation | None = None
    source_ms: int | None = None
    bars: tuple[tuple[str, float], ...] = ()
    notes: tuple[str, ...] = ()


class Source(Protocol):
    def start(self) -> None: ...
    def next_frame(self, state: GestureState, metrics: Recorder) -> Tick: ...
    def close(self) -> None: ...
