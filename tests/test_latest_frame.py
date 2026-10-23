from __future__ import annotations

import queue
import time
from collections.abc import Callable

import numpy as np
import pytest

from fakes import World
from gesture_mouse.app import make_camera
from gesture_mouse.config import AppConfig, CameraConfig
from gesture_mouse.errors import CameraLostError
from gesture_mouse.latest_frame import LatestFrameCamera


class ManualCamera:
    def __init__(self) -> None:
        self.frames: queue.Queue[int | BaseException] = queue.Queue()
        self.opened = False
        self.released = False
        self.failed_reads = 7
        self.abort: Callable[[], bool] = lambda: self.released

    def push(self, *items: int | BaseException) -> None:
        for item in items:
            self.frames.put(item)

    def open(self) -> None:
        self.opened = True

    def read(self) -> tuple[np.ndarray, int]:
        while True:
            try:
                item = self.frames.get(timeout=0.05)
            except queue.Empty:
                if self.abort():
                    raise CameraLostError("released") from None
                continue
            if isinstance(item, BaseException):
                raise item
            return np.full((2, 2, 3), item, dtype=np.uint8), item

    def release(self) -> None:
        self.released = True


def wait_until(check: Callable[[], bool], timeout_s: float = 3.0) -> None:
    end = time.monotonic() + timeout_s
    while not check():
        assert time.monotonic() < end, "condition not reached"
        time.sleep(0.005)


@pytest.fixture
def cam() -> ManualCamera:
    return ManualCamera()


def start(cam: ManualCamera, wait_timeout_s: float = 3.0) -> LatestFrameCamera:
    latest = LatestFrameCamera(cam, wait_timeout_s)
    cam.abort = latest._stop.is_set
    latest.open()
    return latest


def test_slow_reader_gets_the_newest_frame(cam: ManualCamera) -> None:
    latest = start(cam)
    try:
        cam.push(1, 2, 3)
        wait_until(lambda: latest.captured == 3)
        frame, ts = latest.read()
        assert ts == 3 and frame[0, 0, 0] == 3
        assert latest.replaced == 2
        cam.push(4)
        assert latest.read()[1] == 4
        assert latest.replaced == 2
    finally:
        latest.release()


def test_the_slot_never_holds_more_than_one_frame(cam: ManualCamera) -> None:
    latest = start(cam)
    try:
        for burst in range(5):
            cam.push(*range(burst * 10, burst * 10 + 10))
            wait_until(lambda b=burst: latest.captured == (b + 1) * 10)
            assert latest.read()[1] == burst * 10 + 9
        assert latest.replaced == 5 * 9
    finally:
        latest.release()


def test_camera_errors_reach_the_reader(cam: ManualCamera) -> None:
    latest = start(cam)
    try:
        cam.push(CameraLostError("unplugged"))
        with pytest.raises(CameraLostError, match="unplugged"):
            latest.read()
    finally:
        latest.release()


def test_no_new_frame_times_out(cam: ManualCamera) -> None:
    latest = start(cam, wait_timeout_s=0.1)
    try:
        with pytest.raises(CameraLostError, match="No new camera frame"):
            latest.read()
    finally:
        latest.release()


def test_release_stops_the_thread_and_the_camera(cam: ManualCamera) -> None:
    latest = start(cam)
    latest.release()
    assert cam.released
    assert latest._thread is None
    latest.release()


def test_attributes_come_from_the_wrapped_camera(cam: ManualCamera) -> None:
    assert LatestFrameCamera(cam).failed_reads == 7


def test_config_turns_the_wrapper_on() -> None:
    world = World([None])
    plain = make_camera(CameraConfig(), world.camera)
    wrapped = make_camera(CameraConfig(latest_frame_only=True), world.camera)
    assert not isinstance(plain, LatestFrameCamera)
    assert isinstance(wrapped, LatestFrameCamera)


class PacedCamera(ManualCamera):
    def __init__(self) -> None:
        super().__init__()
        self.count = 0

    def read(self) -> tuple[np.ndarray, int]:
        if self.released:
            raise CameraLostError("released")
        time.sleep(0.002)
        self.count += 1
        return np.zeros((48, 64, 3), dtype=np.uint8), self.count


def test_app_runs_with_latest_frame_only() -> None:
    cfg = AppConfig(camera=CameraConfig(latest_frame_only=True))
    world = World([None] * 5)
    paced = PacedCamera()
    world.camera = lambda c: paced  # type: ignore[method-assign]
    assert world.run(cfg=cfg, max_frames=5) == 0
    assert paced.opened and paced.released
