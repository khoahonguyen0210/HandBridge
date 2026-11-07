from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from gesture_mouse.config import AppConfig, TrackerConfig
from gesture_mouse.errors import ConfigError
from gesture_mouse.hand_tracker import HandTracker

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "replay_benchmark.py"


@pytest.fixture(scope="module")
def rb() -> ModuleType:
    spec = importlib.util.spec_from_file_location("replay_benchmark", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["replay_benchmark"] = module
    spec.loader.exec_module(module)
    return module


def test_variants_cover_every_combination(rb: ModuleType) -> None:
    configs = rb.variants(AppConfig(), ["video", "live_stream"], ["cpu", "gpu"], [])
    names = [rb.variant_name(c, (320, 240)) for c in configs]
    assert names == [
        "video/cpu/hand_landmarker/320x240",
        "video/gpu/hand_landmarker/320x240",
        "live_stream/cpu/hand_landmarker/320x240",
        "live_stream/gpu/hand_landmarker/320x240",
    ]


def test_no_options_keeps_the_config(rb: ModuleType) -> None:
    [cfg] = rb.variants(AppConfig(), [], [], [])
    assert cfg == AppConfig()
    assert rb.variant_name(cfg, None) == "video/cpu/hand_landmarker/recorded"


def test_spread_of_p95(rb: ModuleType) -> None:
    def run(name: str, p95: float) -> dict:
        return {"variant": name, "stages_ms": {"frame_age": {"p95": p95}}}

    out = rb.spread([run("a", 40.0), run("a", 46.0), run("b", 30.0)])
    assert out["a"] == {"p95_min": 40.0, "p95_max": 46.0, "p95_spread": 6.0}
    assert out["b"]["p95_spread"] == 0.0


def test_model_size(rb: ModuleType, tmp_path: Path) -> None:
    model = tmp_path / "m.task"
    model.write_bytes(b"12345")
    assert rb.model_bytes(str(model)) == 5
    assert rb.model_bytes(str(tmp_path / "none.task")) is None


def test_missing_clip_folder_exits_2(
    rb: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "argv", ["replay_benchmark.py", "--clips", str(tmp_path)])
    assert rb.main() == 2


@pytest.mark.hardware
def test_gpu_delegate_works_or_gives_a_config_error() -> None:
    tracker = HandTracker(TrackerConfig(delegate="gpu"))
    try:
        tracker.start()
    except ConfigError as exc:
        assert "delegate" in str(exc)
    finally:
        tracker.close()
