from __future__ import annotations

import math

import pytest

from gesture_mouse.metrics import CpuMeter, FpsCounter, FrameGapCounter, Recorder, summarize


def test_u_met_01_summary_of_known_values() -> None:
    s = summarize(range(1, 101))
    assert s == {"p50": 50.5, "p95": 95, "p99": 99, "max": 100, "count": 100}
    assert summarize([3.0])["p99"] == 3.0
    assert summarize([4, 1, 3])["p50"] == 3


def test_empty_summary() -> None:
    s = summarize([])
    assert s["count"] == 0 and math.isnan(s["p50"]) and math.isnan(s["p99"])


def test_u_met_02_timer_records_durations() -> None:
    ticks = iter([1.000, 1.004, 2.000, 2.010])
    rec = Recorder(clock=lambda: next(ticks))
    with rec.time("inference"):
        pass
    with rec.time("inference"):
        pass
    assert list(rec.samples["inference"]) == pytest.approx([4.0, 10.0])
    assert rec.summary()["inference"]["max"] == pytest.approx(10.0)


def test_recorder_bounds_memory() -> None:
    rec = Recorder(max_samples=3)
    for i in range(10):
        rec.add("total", float(i))
    assert list(rec.samples["total"]) == [7.0, 8.0, 9.0]


def test_fps_counter() -> None:
    fps = FpsCounter(window=5)
    assert fps.tick(0.0) == 0.0
    for i in range(1, 10):
        value = fps.tick(i / 30)
    assert value == pytest.approx(30.0)


def test_recorder_keeps_frame_age() -> None:
    rec = Recorder()
    rec.add("frame_age", 12.0)
    assert rec.summary()["frame_age"]["p50"] == 12.0


def test_frame_gaps_count_missed_frames() -> None:
    gaps = FrameGapCounter(source_fps=30)
    for t in (0.0, 33.3, 66.7, 166.7, 200.0):
        gaps.add(t)
    assert gaps.processed == 5
    assert gaps.missed == 2
    assert gaps.missed_pct() == pytest.approx(100 * 2 / 7)


def test_frame_gaps_with_unknown_fps() -> None:
    gaps = FrameGapCounter(source_fps=0)
    gaps.add(0.0)
    gaps.add(500.0)
    assert gaps.missed == 0 and gaps.missed_pct() == 0.0


def test_cpu_meter() -> None:
    wall = iter([0.0, 2.0])
    cpu = iter([0.0, 1.0])
    meter = CpuMeter(wall=lambda: next(wall), cpu=lambda: next(cpu), cores=4)
    assert meter.read() == {"one_core_pct": 50.0, "machine_pct": 12.5}
