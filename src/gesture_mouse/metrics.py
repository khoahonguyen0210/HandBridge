from __future__ import annotations

import math
import os
import platform
import sys
import time
from collections import deque
from collections.abc import Callable, Iterable
from importlib import metadata
from types import TracebackType

STAGES = ("capture", "preprocess", "inference", "recognize", "dispatch", "draw", "display")
SERIES = (*STAGES, "frame_age", "total")
PACKAGES = (
    "mediapipe",
    "opencv-contrib-python",
    "numpy",
    "pyautogui",
    "onnxruntime",
    "h5py",
    "gesture-mouse",
)


def percentile(data: list[float], q: float) -> float:
    return data[max(0, math.ceil(q * len(data)) - 1)]


def summarize(samples: Iterable[float]) -> dict[str, float]:
    data = sorted(samples)
    n = len(data)
    if n == 0:
        nan = math.nan
        return {"p50": nan, "p95": nan, "p99": nan, "max": nan, "count": 0}
    mid = n // 2
    p50 = data[mid] if n % 2 else (data[mid - 1] + data[mid]) / 2
    return {
        "p50": p50,
        "p95": percentile(data, 0.95),
        "p99": percentile(data, 0.99),
        "max": data[-1],
        "count": n,
    }


class StageTimer:
    def __init__(self, recorder: Recorder, stage: str) -> None:
        self.recorder = recorder
        self.stage = stage
        self._start = 0.0

    def __enter__(self) -> StageTimer:
        self._start = self.recorder.clock()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.recorder.add(self.stage, (self.recorder.clock() - self._start) * 1000.0)


class Recorder:
    def __init__(
        self,
        max_samples: int | None = None,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        self.clock = clock
        self.samples: dict[str, deque[float]] = {s: deque(maxlen=max_samples) for s in SERIES}

    def time(self, stage: str) -> StageTimer:
        return StageTimer(self, stage)

    def add(self, stage: str, ms: float) -> None:
        self.samples[stage].append(ms)

    def summary(self) -> dict[str, dict[str, float]]:
        return {stage: summarize(values) for stage, values in self.samples.items()}


class FpsCounter:
    def __init__(self, window: int = 30) -> None:
        self._times: deque[float] = deque(maxlen=window)

    def tick(self, t_s: float) -> float:
        self._times.append(t_s)
        if len(self._times) < 2:
            return 0.0
        span = self._times[-1] - self._times[0]
        return (len(self._times) - 1) / span if span > 0 else 0.0


class FrameGapCounter:
    def __init__(self, source_fps: float) -> None:
        self.interval_ms = 1000.0 / source_fps if source_fps > 0 else 0.0
        self.processed = 0
        self.missed = 0
        self._last_ms: float | None = None

    def add(self, timestamp_ms: float) -> None:
        if self._last_ms is not None and self.interval_ms > 0:
            slots = round((timestamp_ms - self._last_ms) / self.interval_ms)
            self.missed += max(0, slots - 1)
        self._last_ms = timestamp_ms
        self.processed += 1

    def missed_pct(self) -> float:
        total = self.processed + self.missed
        return 100.0 * self.missed / total if total else 0.0


class CpuMeter:
    def __init__(
        self,
        wall: Callable[[], float] = time.perf_counter,
        cpu: Callable[[], float] = time.process_time,
        cores: int | None = None,
    ) -> None:
        self._wall = wall
        self._cpu = cpu
        self.cores = cores or os.cpu_count() or 1
        self._start_wall = wall()
        self._start_cpu = cpu()

    def reset(self) -> None:
        self._start_wall = self._wall()
        self._start_cpu = self._cpu()

    def read(self) -> dict[str, float]:
        wall = self._wall() - self._start_wall
        busy = self._cpu() - self._start_cpu
        one_core = 100.0 * busy / wall if wall > 0 else 0.0
        return {"one_core_pct": one_core, "machine_pct": one_core / self.cores}


def package_versions() -> dict[str, str]:
    out = {}
    for name in PACKAGES:
        try:
            out[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            out[name] = "not installed"
    return out


def machine_record() -> dict[str, object]:
    return {
        "platform": platform.platform(),
        "processor": platform.processor(),
        "cores": os.cpu_count(),
        "python": sys.version.split()[0],
        "packages": package_versions(),
    }


def rounded(summary: dict[str, dict[str, float]], digits: int = 3) -> dict[str, dict[str, float]]:
    return {stage: {k: round(v, digits) for k, v in s.items()} for stage, s in summary.items()}


def stage_table(stages: dict[str, dict[str, float]]) -> str:
    lines = [f"{'stage':<11}{'p50':>9}{'p95':>9}{'p99':>9}{'max':>9}  (ms)"]
    for stage, s in stages.items():
        lines.append(f"{stage:<11}{s['p50']:>9.2f}{s['p95']:>9.2f}{s['p99']:>9.2f}{s['max']:>9.2f}")
    return "\n".join(lines)
