from __future__ import annotations

import logging
import os
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from gesture_mouse.config import TrackerConfig
from gesture_mouse.errors import ConfigError, ModelNotFoundError
from gesture_mouse.gesture_recognizer import HandObservation
from gesture_mouse.metrics import summarize

log = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
FETCH_COMMAND = "python scripts/fetch_model.py"


def resolve_model_path(path: str) -> Path:
    p = Path(path)
    if p.is_absolute() or p.exists():
        return p
    fallback = PROJECT_ROOT / p
    return fallback if fallback.exists() else p


def check_model(path: str) -> Path:
    p = resolve_model_path(path)
    if not p.is_file() or p.stat().st_size == 0:
        raise ModelNotFoundError(
            f"Hand model not found or empty: {p}. Download it with: {FETCH_COMMAND}"
        )
    return p


def observation_from_result(result: Any) -> HandObservation | None:
    hands = getattr(result, "hand_landmarks", None)
    if not hands:
        return None
    points = np.array([(p.x, p.y, p.z) for p in hands[0]], dtype=float)
    if points.shape != (21, 3):
        return None
    handedness: str | None = None
    score: float | None = None
    categories = getattr(result, "handedness", None)
    if categories and categories[0]:
        handedness = categories[0][0].category_name
        score = float(categories[0][0].score)
    return HandObservation(points, handedness, score)


class HandTracker:
    running_mode = "VIDEO"

    def __init__(self, cfg: TrackerConfig) -> None:
        self.cfg = cfg
        self.model_path = check_model(cfg.model_path)
        self._landmarker: Any = None
        self._mp: Any = None
        self._cv2: Any = None
        self._last_ts = -1

    def start(self) -> None:
        os.environ.setdefault("GLOG_minloglevel", "2")
        import cv2
        import mediapipe as mp
        from mediapipe.tasks.python import BaseOptions, vision

        delegate = getattr(BaseOptions.Delegate, self.cfg.delegate.upper())
        options = vision.HandLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(self.model_path), delegate=delegate),
            running_mode=getattr(vision.RunningMode, self.running_mode),
            num_hands=1,
            min_hand_detection_confidence=self.cfg.min_hand_detection_confidence,
            min_hand_presence_confidence=self.cfg.min_hand_presence_confidence,
            min_tracking_confidence=self.cfg.min_tracking_confidence,
            **self._extra_options(),
        )
        self._mp = mp
        self._cv2 = cv2
        try:
            self._landmarker = vision.HandLandmarker.create_from_options(options)
        except (NotImplementedError, RuntimeError) as exc:
            if self.cfg.delegate == "cpu":
                raise
            reason = str(exc).strip().splitlines()[-1]
            raise ConfigError(
                f"tracker.delegate = {self.cfg.delegate!r} does not work with this MediaPipe "
                f"package ({reason}). Use delegate = 'cpu'."
            ) from exc
        log.info(
            "Hand model loaded from %s (%s mode, %s)",
            self.model_path,
            self.running_mode,
            self.cfg.delegate.upper(),
        )

    def _extra_options(self) -> dict[str, Any]:
        return {}

    def next_timestamp(self, timestamp_ms: int) -> int:
        ts = max(int(timestamp_ms), self._last_ts + 1)
        self._last_ts = ts
        return ts

    def _image(self, frame_bgr: np.ndarray) -> Any:
        rgb = self._cv2.cvtColor(frame_bgr, self._cv2.COLOR_BGR2RGB)
        return self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb)

    def detect(self, frame_bgr: np.ndarray, timestamp_ms: int) -> HandObservation | None:
        if self._landmarker is None:
            self.start()
        result = self._landmarker.detect_for_video(
            self._image(frame_bgr), self.next_timestamp(timestamp_ms)
        )
        return observation_from_result(result)

    def close(self) -> None:
        landmarker, self._landmarker = self._landmarker, None
        if landmarker is not None:
            try:
                landmarker.close()
            except Exception:
                log.exception("Error while closing the hand tracker")


class LiveStreamHandTracker(HandTracker):
    running_mode = "LIVE_STREAM"

    def __init__(
        self,
        cfg: TrackerConfig,
        clock: Callable[[], float] = time.perf_counter,
        max_pending: int = 64,
    ) -> None:
        super().__init__(cfg)
        self.clock = clock
        self.max_pending = max_pending
        self.sent = 0
        self.results = 0
        self.dropped = 0
        self.result_ms: deque[float] = deque(maxlen=100_000)
        self.result_timestamp_ms: int | None = None
        self._latest: HandObservation | None = None
        self._pending: dict[int, tuple[float, Any]] = {}
        self._lock = threading.Lock()

    def _extra_options(self) -> dict[str, Any]:
        return {"result_callback": self._on_result}

    def detect(self, frame_bgr: np.ndarray, timestamp_ms: int) -> HandObservation | None:
        if self._landmarker is None:
            self.start()
        ts = self.next_timestamp(timestamp_ms)
        image = self._image(frame_bgr)
        with self._lock:
            self._pending[ts] = (self.clock(), image)
            self.sent += 1
            while len(self._pending) > self.max_pending:
                self._pending.pop(next(iter(self._pending)))
                self.dropped += 1
        self._landmarker.detect_async(image, ts)
        with self._lock:
            return self._latest

    def _on_result(self, result: Any, image: Any, timestamp_ms: int) -> None:
        obs = observation_from_result(result)
        now = self.clock()
        with self._lock:
            entry = self._pending.pop(timestamp_ms, None)
            older = [ts for ts in self._pending if ts < timestamp_ms]
            for ts in older:
                del self._pending[ts]
            self.dropped += len(older)
            self.results += 1
            if entry is not None:
                self.result_ms.append((now - entry[0]) * 1000.0)
            self._latest = obs
            self.result_timestamp_ms = timestamp_ms

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "frames_sent": self.sent,
                "results": self.results,
                "dropped_by_mediapipe": self.dropped,
                "result_ms": summarize(self.result_ms),
            }


def create_tracker(cfg: TrackerConfig) -> HandTracker:
    if cfg.running_mode == "live_stream":
        return LiveStreamHandTracker(cfg)
    return HandTracker(cfg)
