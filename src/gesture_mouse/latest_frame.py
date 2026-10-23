from __future__ import annotations

import logging
import threading
from typing import Any, Protocol

import numpy as np

from gesture_mouse.errors import CameraLostError

log = logging.getLogger(__name__)

Frame = tuple[np.ndarray, int]


class FrameSource(Protocol):
    def open(self) -> None: ...
    def read(self) -> Frame: ...
    def release(self) -> None: ...


class LatestFrameCamera:
    def __init__(self, camera: FrameSource, wait_timeout_s: float = 3.0) -> None:
        self.camera = camera
        self.wait_timeout_s = wait_timeout_s
        self.captured = 0
        self.replaced = 0
        self._slot: Frame | None = None
        self._error: BaseException | None = None
        self._stop = threading.Event()
        self._ready = threading.Condition()
        self._thread: threading.Thread | None = None

    def __getattr__(self, name: str) -> Any:
        if name == "camera":
            raise AttributeError(name)
        return getattr(self.camera, name)

    def open(self) -> None:
        self.camera.open()
        self._stop.clear()
        self._thread = threading.Thread(target=self._capture, name="frame-capture", daemon=True)
        self._thread.start()

    def _capture(self) -> None:
        while not self._stop.is_set():
            try:
                frame = self.camera.read()
            except BaseException as exc:
                with self._ready:
                    self._error = exc
                    self._ready.notify_all()
                return
            with self._ready:
                if self._slot is not None:
                    self.replaced += 1
                self._slot = frame
                self.captured += 1
                self._ready.notify_all()

    def read(self) -> Frame:
        with self._ready:
            has_news = self._ready.wait_for(
                lambda: self._slot is not None or self._error is not None or self._stop.is_set(),
                timeout=self.wait_timeout_s,
            )
            if self._slot is not None:
                frame, self._slot = self._slot, None
                return frame
            if self._error is not None:
                raise self._error
            if not has_news:
                raise CameraLostError(f"No new camera frame within {self.wait_timeout_s:g} s.")
            raise CameraLostError("The camera is not open.")

    def release(self) -> None:
        self._stop.set()
        with self._ready:
            self._ready.notify_all()
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(timeout=self.wait_timeout_s)
            if thread.is_alive():
                log.warning("The capture thread did not stop in time")
        self._slot = None
        self.camera.release()
