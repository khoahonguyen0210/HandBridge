from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Protocol

import numpy as np

from gesture_mouse.config import GestureConfig
from gesture_mouse.geometry import (
    INDEX_TIP,
    MIDDLE_TIP,
    THUMB_TIP,
    classify_pose,
    intent_for,
)
from gesture_mouse.gesture_recognizer import GestureState
from gesture_mouse.inputs import HandObservation, InputFrame, Intent, Tick
from gesture_mouse.metrics import Recorder

log = logging.getLogger(__name__)

PINCH_STATES = (GestureState.PINCH_PENDING, GestureState.DRAGGING)


class CameraLike(Protocol):
    def open(self) -> None: ...
    def read(self) -> tuple[np.ndarray, int]: ...
    def release(self) -> None: ...


class TrackerLike(Protocol):
    def start(self) -> None: ...
    def detect(self, frame_bgr: np.ndarray, timestamp_ms: int) -> HandObservation | None: ...
    def close(self) -> None: ...


class CameraFrameReader:
    def __init__(self, gesture: GestureConfig) -> None:
        self.g = gesture

    def read(
        self, obs: HandObservation | None, t_ms: int, state: GestureState
    ) -> InputFrame | None:
        if obs is None:
            return None
        lm = obs.landmarks
        pose = classify_pose(lm, self.g)
        intent = intent_for(
            pose,
            self.g,
            left_active=state in PINCH_STATES,
            right_active=state is GestureState.RIGHT_LATCHED,
        )
        pinching = intent is Intent.LEFT_PINCH and state in PINCH_STATES
        return InputFrame(
            intent=intent,
            pointer=pinch_mid(lm) if pinching else point_of(lm, INDEX_TIP),
            scroll_y=float(lm[INDEX_TIP][1] + lm[MIDDLE_TIP][1]) / 2,
            t_ms=t_ms,
            debug={"ratio_ti": pose.ratio_ti, "ratio_tm": pose.ratio_tm},
        )


def point_of(lm: np.ndarray, idx: int) -> tuple[float, float]:
    return float(lm[idx][0]), float(lm[idx][1])


def pinch_mid(lm: np.ndarray) -> tuple[float, float]:
    return (
        float(lm[THUMB_TIP][0] + lm[INDEX_TIP][0]) / 2,
        float(lm[THUMB_TIP][1] + lm[INDEX_TIP][1]) / 2,
    )


class CameraSource:
    def __init__(
        self,
        camera: CameraLike,
        tracker: TrackerLike,
        gesture: GestureConfig,
        mirror: Callable[[np.ndarray], np.ndarray],
    ) -> None:
        self.camera = camera
        self.tracker = tracker
        self.reader = CameraFrameReader(gesture)
        self.mirror = mirror

    def start(self) -> None:
        self.camera.open()
        self.tracker.start()

    def next_frame(self, state: GestureState, metrics: Recorder) -> Tick:
        with metrics.time("capture"):
            image, t_ms = self.camera.read()
        with metrics.time("preprocess"):
            image = self.mirror(image)
        with metrics.time("inference"):
            obs = self.tracker.detect(image, t_ms)
            frame = self.reader.read(obs, t_ms, state)
        return Tick(
            image=image,
            frame=frame,
            t_ms=t_ms,
            hand=obs,
            source_ms=getattr(self.tracker, "result_timestamp_ms", None),
        )

    def close(self) -> None:
        steps = (("close tracker", self.tracker.close), ("release camera", self.camera.release))
        for name, step in steps:
            try:
                step()
            except Exception:
                log.exception("Could not %s", name)
