from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from fakes import FakeSession

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "emg_benchmark.py"


@pytest.fixture(scope="module")
def eb() -> ModuleType:
    spec = importlib.util.spec_from_file_location("emg_benchmark", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["emg_benchmark"] = module
    spec.loader.exec_module(module)
    return module


class StepClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        self.now += 0.001
        return self.now


@pytest.mark.parametrize(("chunk", "chunk_ms"), [(20, 10.0), (80, 40.0)])
def test_time_chunks_reports_each_timed_call(eb: ModuleType, chunk: int, chunk_ms: float) -> None:
    session = FakeSession(("a", "b"))
    row = eb.time_chunks(session, chunk, warmup=5, runs=40, clock=StepClock())
    assert len(session.lengths) == 45
    assert row["chunk_ms"] == chunk_ms
    assert row["compute_ms"]["count"] == 40
    assert row["compute_ms"]["p50"] == pytest.approx(1.0)
    assert row["real_time_factor"]["p50"] == pytest.approx(1.0 / chunk_ms, abs=1e-4)
