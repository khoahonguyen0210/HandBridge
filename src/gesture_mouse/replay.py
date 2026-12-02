from __future__ import annotations

import csv
import math
import time
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from gesture_mouse.app import GestureMouseApp, mirror_frame
from gesture_mouse.camera_source import CameraSource, TrackerLike
from gesture_mouse.config import AppConfig
from gesture_mouse.errors import CameraOpenError, ConfigError, EndOfInput
from gesture_mouse.gesture_recognizer import Action, ActionType
from gesture_mouse.inputs import HandObservation
from gesture_mouse.metrics import CpuMeter, Recorder, rounded
from gesture_mouse.mouse_controller import DryRunBackend, MouseController
from gesture_mouse.overlay import draw_overlay

CLIP_LABELS = ("none", "point", "left_click", "right_click", "drag", "scroll")
LABEL_FILE = "labels.csv"
DEFAULT_FPS = 30.0

CaptureFactory = Callable[[str], Any]


class EndOfClip(EndOfInput):
    pass


def opencv_file(path: str) -> Any:
    import cv2

    return cv2.VideoCapture(path)


def parse_size(text: str) -> tuple[int, int]:
    try:
        width, height = (int(part) for part in text.lower().split("x"))
    except ValueError:
        raise ConfigError(f"resolution must look like 640x480, not {text!r}") from None
    if width <= 0 or height <= 0:
        raise ConfigError(f"resolution must be positive, not {text!r}")
    return width, height


class ReplayCamera:
    def __init__(
        self,
        path: Path,
        size: tuple[int, int] | None = None,
        clock: Callable[[], float] = time.perf_counter,
        sleep: Callable[[float], None] = time.sleep,
        capture_factory: CaptureFactory = opencv_file,
    ) -> None:
        self.path = path
        self.size = size
        self._clock = clock
        self._sleep = sleep
        self._factory = capture_factory
        self._cap: Any = None
        self.fps = DEFAULT_FPS
        self.reported: dict[str, float] = {}
        self.failed_reads = 0
        self.skipped = 0
        self.delivered = 0
        self._start = 0.0
        self._next = 0

    def open(self) -> None:
        cap = self._factory(str(self.path))
        if cap is None or not cap.isOpened():
            raise CameraOpenError(f"Could not open clip {self.path}")
        self._cap = cap
        fps = float(cap.get(5) or 0.0)
        self.fps = fps if fps > 0 and math.isfinite(fps) else DEFAULT_FPS
        width, height = self.size or (int(cap.get(3)), int(cap.get(4)))
        self.reported = {"width": float(width), "height": float(height), "fps": self.fps}
        self._start = self._clock()
        self._next = 0

    def read(self) -> tuple[np.ndarray, int]:
        if self._cap is None:
            raise EndOfClip(f"{self.path} is not open")
        due = math.floor((self._clock() - self._start) * self.fps)
        if due < self._next:
            self._sleep(self._start + self._next / self.fps - self._clock())
            due = self._next
        while self._next < due:
            if not self._cap.grab():
                raise EndOfClip(str(self.path))
            self._next += 1
            self.skipped += 1
        ok, frame = self._cap.read()
        if not ok or frame is None:
            raise EndOfClip(str(self.path))
        self._next += 1
        self.delivered += 1
        stamp = int((self._start + due / self.fps) * 1000)
        return self._resize(np.asarray(frame)), stamp

    def _resize(self, frame: np.ndarray) -> np.ndarray:
        if self.size is None or (frame.shape[1], frame.shape[0]) == self.size:
            return frame
        import cv2

        return np.asarray(cv2.resize(frame, self.size, interpolation=cv2.INTER_AREA))

    def release(self) -> None:
        cap, self._cap = self._cap, None
        if cap is not None:
            cap.release()


@dataclass(frozen=True)
class Clip:
    path: Path
    label: str


def load_labels(folder: Path) -> list[Clip]:
    label_file = folder / LABEL_FILE
    if not label_file.is_file():
        raise ConfigError(f"label file not found: {label_file}")
    clips: list[Clip] = []
    problems: list[str] = []
    with label_file.open(newline="", encoding="utf-8") as fh:
        for line, row in enumerate(csv.DictReader(fh), start=2):
            name, label = (row.get("clip") or "").strip(), (row.get("label") or "").strip()
            if label not in CLIP_LABELS:
                problems.append(f"line {line}: unknown label {label!r}")
            elif not (folder / name).is_file():
                problems.append(f"line {line}: clip not found: {name}")
            else:
                clips.append(Clip(folder / name, label))
    if problems:
        raise ConfigError(problems)
    if not clips:
        raise ConfigError(f"no clips listed in {label_file}")
    return clips


def append_label(folder: Path, clip_name: str, label: str) -> None:
    if label not in CLIP_LABELS:
        raise ConfigError(f"unknown label {label!r}")
    label_file = folder / LABEL_FILE
    new = not label_file.exists()
    with label_file.open("a", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        if new:
            writer.writerow(["clip", "label"])
        writer.writerow([clip_name, label])


def clip_outcome(counts: Counter[ActionType]) -> str:
    if counts[ActionType.DRAG_START]:
        return "drag"
    if counts[ActionType.RIGHT_CLICK]:
        return "right_click"
    if counts[ActionType.LEFT_CLICK]:
        return "left_click"
    if counts[ActionType.SCROLL]:
        return "scroll"
    if counts[ActionType.MOVE]:
        return "point"
    return "none"


def clip_correct(label: str, counts: Counter[ActionType]) -> bool:
    if clip_outcome(counts) != label:
        return False
    if label == "left_click":
        return counts[ActionType.LEFT_CLICK] == 1
    if label == "right_click":
        return counts[ActionType.RIGHT_CLICK] == 1
    return True


class RecordingMouse(MouseController):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.counts: Counter[ActionType] = Counter()

    def apply(self, action: Action) -> None:
        self.counts[action.type] += 1
        super().apply(action)


@dataclass
class ClipResult:
    clip: str
    label: str
    outcome: str
    correct: bool
    frames: int
    hand_frames: int
    skipped: int
    counts: dict[str, int] = field(default_factory=dict)
    tracker: dict[str, Any] = field(default_factory=dict)


def accuracy_report(results: Iterable[ClipResult]) -> dict[str, Any]:
    rows = list(results)
    confusion: Counter[tuple[str, str]] = Counter((r.label, r.outcome) for r in rows)
    per_label = {
        label: {
            "clips": sum(r.label == label for r in rows),
            "correct": sum(r.label == label and r.correct for r in rows),
        }
        for label in CLIP_LABELS
    }
    correct = sum(r.correct for r in rows)
    return {
        "clips": len(rows),
        "correct": correct,
        "accuracy": correct / len(rows) if rows else math.nan,
        "per_label": per_label,
        "confusion": [
            {"label": label, "outcome": outcome, "clips": n}
            for (label, outcome), n in sorted(confusion.items())
        ],
    }


class NoDisplay:
    def show(self, frame: np.ndarray) -> None:
        pass

    def poll_key(self) -> int:
        return -1

    def is_open(self) -> bool:
        return True

    def close(self) -> None:
        pass


class CountingTracker:
    def __init__(self, tracker: TrackerLike) -> None:
        self.tracker = tracker
        self.hand_frames = 0

    def start(self) -> None:
        self.tracker.start()

    def detect(self, frame: np.ndarray, timestamp_ms: int) -> HandObservation | None:
        obs = self.tracker.detect(frame, timestamp_ms)
        self.hand_frames += obs is not None
        return obs

    @property
    def result_timestamp_ms(self) -> int | None:
        return getattr(self.tracker, "result_timestamp_ms", None)

    def stats(self) -> dict[str, Any]:
        stats = getattr(self.tracker, "stats", None)
        return stats() if callable(stats) else {}

    def close(self) -> None:
        self.tracker.close()


def run_clip(
    cfg: AppConfig,
    clip: Clip,
    tracker: TrackerLike,
    metrics: Recorder,
    size: tuple[int, int] | None = None,
    camera_factory: Callable[..., ReplayCamera] = ReplayCamera,
    draw: Callable[..., None] = draw_overlay,
    warmup_frames: int = 3,
) -> ClipResult:
    camera = camera_factory(clip.path, size)
    counting = CountingTracker(tracker)
    mouse = RecordingMouse(DryRunBackend(), cfg.cursor)
    try:
        counting.start()
        width, height = size or (640, 480)
        blank = np.zeros((height, width, 3), dtype=np.uint8)
        for _ in range(warmup_frames):
            tracker.detect(blank, int(time.perf_counter() * 1000))
        camera.open()
        source = CameraSource(camera, counting, cfg.gesture, mirror_frame)
        app = GestureMouseApp(cfg, source, mouse, NoDisplay(), dry_run=True, draw=draw)
        app.metrics = metrics
        while True:
            try:
                app.step()
            except EndOfClip:
                break
    finally:
        mouse.release_all()
        counting.close()
        camera.release()
    return ClipResult(
        clip=clip.path.name,
        label=clip.label,
        outcome=clip_outcome(mouse.counts),
        correct=clip_correct(clip.label, mouse.counts),
        frames=camera.delivered,
        hand_frames=counting.hand_frames,
        skipped=camera.skipped,
        counts={kind.value: n for kind, n in mouse.counts.items()},
        tracker=counting.stats(),
    )


def run_set(
    cfg: AppConfig,
    clips: list[Clip],
    tracker_factory: Callable[[AppConfig], TrackerLike],
    size: tuple[int, int] | None = None,
    camera_factory: Callable[..., ReplayCamera] = ReplayCamera,
    draw: Callable[..., None] = draw_overlay,
) -> dict[str, Any]:
    metrics = Recorder()
    cpu = CpuMeter()
    results = [
        run_clip(cfg, clip, tracker_factory(cfg), metrics, size, camera_factory, draw)
        for clip in clips
    ]
    frames = sum(r.frames for r in results)
    skipped = sum(r.skipped for r in results)
    sent = sum(r.tracker.get("frames_sent", 0) for r in results)
    dropped = sum(r.tracker.get("dropped_by_mediapipe", 0) for r in results)
    return {
        "running_mode": cfg.tracker.running_mode,
        "dropped_by_mediapipe": dropped,
        "dropped_by_mediapipe_pct": 100.0 * dropped / sent if sent else 0.0,
        "accuracy": accuracy_report(results),
        "frames": frames,
        "frames_with_hand": sum(r.hand_frames for r in results),
        "skipped_frames": skipped,
        "skipped_frame_pct": 100.0 * skipped / (frames + skipped) if frames + skipped else 0.0,
        "cpu": cpu.read(),
        "stages_ms": rounded(metrics.summary()),
        "clips": [vars(r) for r in results],
    }
