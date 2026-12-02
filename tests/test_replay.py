from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from gesture_mouse.config import AppConfig
from gesture_mouse.errors import CameraOpenError, ConfigError
from gesture_mouse.gesture_recognizer import ActionType
from gesture_mouse.inputs import HandObservation
from gesture_mouse.replay import (
    Clip,
    EndOfClip,
    ReplayCamera,
    accuracy_report,
    append_label,
    clip_correct,
    clip_outcome,
    load_labels,
    parse_size,
    run_set,
)
from helpers import make_hand


class FakeClock:
    def __init__(self) -> None:
        self.now = 100.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += max(0.0, seconds)


class FakeCap:
    def __init__(self, count: int, fps: float = 10.0, opened: bool = True) -> None:
        self.frames = [np.full((48, 64, 3), i, dtype=np.uint8) for i in range(count)]
        self.fps = fps
        self.opened = opened
        self.pos = 0
        self.released = False

    def isOpened(self) -> bool:  # noqa: N802
        return self.opened

    def get(self, prop: int) -> float:
        return {3: 64.0, 4: 48.0, 5: self.fps}[prop]

    def grab(self) -> bool:
        if self.pos >= len(self.frames):
            return False
        self.pos += 1
        return True

    def read(self) -> tuple[bool, np.ndarray | None]:
        if self.pos >= len(self.frames):
            return False, None
        self.pos += 1
        return True, self.frames[self.pos - 1]

    def release(self) -> None:
        self.released = True


def replay(cap: FakeCap, clock: FakeClock, size: tuple[int, int] | None = None) -> ReplayCamera:
    cam = ReplayCamera(
        Path("clip.avi"), size, clock=clock, sleep=clock.sleep, capture_factory=lambda p: cap
    )
    cam.open()
    return cam


def test_fast_reader_waits_for_each_frame() -> None:
    clock, cap = FakeClock(), FakeCap(3)
    cam = replay(cap, clock)
    stamps = [cam.read()[1] for _ in range(3)]
    assert stamps == [100000, 100100, 100200]
    assert clock.slept == pytest.approx([0.1, 0.1])
    assert cam.skipped == 0 and cam.delivered == 3
    with pytest.raises(EndOfClip):
        cam.read()


def test_slow_reader_skips_frames_like_a_live_camera() -> None:
    clock, cap = FakeClock(), FakeCap(10)
    cam = replay(cap, clock)
    assert cam.read()[0][0, 0, 0] == 0
    clock.now += 0.35
    frame, stamp = cam.read()
    assert frame[0, 0, 0] == 3 and stamp == 100300
    assert cam.skipped == 2


def test_resize_and_reported_size() -> None:
    pytest.importorskip("cv2")
    clock, cap = FakeClock(), FakeCap(1)
    cam = replay(cap, clock, size=(32, 24))
    assert cam.reported == {"width": 32.0, "height": 24.0, "fps": 10.0}
    assert cam.read()[0].shape == (24, 32, 3)


def test_missing_fps_falls_back_to_30() -> None:
    cam = replay(FakeCap(1, fps=0.0), FakeClock())
    assert cam.fps == 30.0


def test_unreadable_clip_is_an_open_error() -> None:
    cam = ReplayCamera(Path("x.avi"), capture_factory=lambda p: FakeCap(1, opened=False))
    with pytest.raises(CameraOpenError):
        cam.open()


def test_release_is_safe_twice() -> None:
    cap = FakeCap(1)
    cam = replay(cap, FakeClock())
    cam.release()
    cam.release()
    assert cap.released
    with pytest.raises(EndOfClip):
        cam.read()


def test_real_video_file_round_trip(tmp_path: Path) -> None:
    cv2 = pytest.importorskip("cv2")
    path = tmp_path / "clip.avi"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 20.0, (64, 48))
    for i in range(5):
        writer.write(np.full((48, 64, 3), i * 40, dtype=np.uint8))
    writer.release()
    clock = FakeClock()
    cam = ReplayCamera(path, clock=clock, sleep=clock.sleep)
    cam.open()
    assert cam.fps == pytest.approx(20.0)
    frames = []
    with pytest.raises(EndOfClip):
        while True:
            frames.append(cam.read()[0])
    cam.release()
    assert len(frames) == 5


@pytest.mark.parametrize("text", ["640x480", "640X480"])
def test_parse_size(text: str) -> None:
    assert parse_size(text) == (640, 480)


@pytest.mark.parametrize("text", ["640", "ax480", "0x480", "640x-1"])
def test_parse_size_rejects_bad_text(text: str) -> None:
    with pytest.raises(ConfigError):
        parse_size(text)


def test_labels_round_trip(tmp_path: Path) -> None:
    for name in ("a.avi", "b.avi"):
        (tmp_path / name).write_bytes(b"x")
    append_label(tmp_path, "a.avi", "left_click")
    append_label(tmp_path, "b.avi", "none")
    clips = load_labels(tmp_path)
    assert [(c.path.name, c.label) for c in clips] == [("a.avi", "left_click"), ("b.avi", "none")]


def test_labels_report_every_problem(tmp_path: Path) -> None:
    (tmp_path / "labels.csv").write_text("clip,label\na.avi,wave\nmissing.avi,none\n")
    (tmp_path / "a.avi").write_bytes(b"x")
    with pytest.raises(ConfigError) as info:
        load_labels(tmp_path)
    assert len(info.value.problems) == 2


def test_labels_file_is_required(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="label file not found"):
        load_labels(tmp_path)
    with pytest.raises(ConfigError):
        append_label(tmp_path, "a.avi", "wave")


@pytest.mark.parametrize(
    ("counts", "outcome"),
    [
        ({}, "none"),
        ({ActionType.MOVE: 9}, "point"),
        ({ActionType.MOVE: 9, ActionType.SCROLL: 2}, "scroll"),
        ({ActionType.LEFT_CLICK: 1}, "left_click"),
        ({ActionType.RIGHT_CLICK: 1, ActionType.LEFT_CLICK: 1}, "right_click"),
        ({ActionType.DRAG_START: 1, ActionType.LEFT_CLICK: 1}, "drag"),
    ],
)
def test_clip_outcome(counts: dict[ActionType, int], outcome: str) -> None:
    assert clip_outcome(Counter(counts)) == outcome


def test_a_click_clip_needs_exactly_one_click() -> None:
    assert clip_correct("left_click", Counter({ActionType.LEFT_CLICK: 1}))
    assert not clip_correct("left_click", Counter({ActionType.LEFT_CLICK: 2}))
    assert not clip_correct("right_click", Counter({ActionType.RIGHT_CLICK: 2}))
    assert not clip_correct("none", Counter({ActionType.MOVE: 1}))
    assert clip_correct("drag", Counter({ActionType.DRAG_START: 1, ActionType.DRAG_END: 1}))


def test_accuracy_report_with_no_clips() -> None:
    report = accuracy_report([])
    assert report["clips"] == 0 and report["accuracy"] != report["accuracy"]


class PoseTracker:
    def __init__(self, hand: HandObservation | None) -> None:
        self.hand = hand
        self.closed = False

    def start(self) -> None:
        pass

    def detect(self, frame: np.ndarray, ts: int) -> HandObservation | None:
        return self.hand

    def close(self) -> None:
        self.closed = True


def test_run_set_scores_each_clip(tmp_path: Path) -> None:
    clips = [Clip(tmp_path / "p.avi", "point"), Clip(tmp_path / "n.avi", "point")]
    hands = {"p.avi": make_hand("point"), "n.avi": None}
    trackers: list[PoseTracker] = []
    order = iter(["p.avi", "n.avi"])

    def tracker_factory(cfg: AppConfig) -> PoseTracker:
        trackers.append(PoseTracker(hands[next(order)]))
        return trackers[-1]

    def camera_factory(path: Path, size: Any) -> ReplayCamera:
        clock = FakeClock()
        return ReplayCamera(
            path, size, clock=clock, sleep=clock.sleep, capture_factory=lambda p: FakeCap(12)
        )

    result = run_set(
        AppConfig(), clips, tracker_factory, camera_factory=camera_factory, draw=lambda *a: None
    )
    assert result["accuracy"]["correct"] == 1
    assert result["accuracy"]["per_label"]["point"] == {"clips": 2, "correct": 1}
    assert [c["outcome"] for c in result["clips"]] == ["point", "none"]
    assert result["frames"] == 24 and result["frames_with_hand"] == 12
    assert result["stages_ms"]["frame_age"]["count"] == 24
    assert all(t.closed for t in trackers)
