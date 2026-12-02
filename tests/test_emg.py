from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest

from fakes import FakeSession, World
from handbridge.__main__ import main
from handbridge.app import EXIT_OK, run_app
from handbridge.config import AppConfig, CursorConfig, EmgConfig, GestureConfig, load_config
from handbridge.emg_decoder import EmgEvent, EmgMapper, EventDecoder, sigmoid
from handbridge.emg_source import (
    EmgRecording,
    EmgSource,
    StreamingModel,
    check_mapping,
    load_session,
    model_info,
    open_emg_source,
)
from handbridge.errors import ConfigError, EndOfInput, ModelNotFoundError
from handbridge.gesture_recognizer import ActionType, GestureRecognizer
from handbridge.inputs import Intent

GESTURES = (
    "index_press",
    "index_release",
    "middle_press",
    "middle_release",
    "thumb_click",
    "thumb_down",
    "thumb_in",
    "thumb_out",
    "thumb_up",
)
HIGH, LOW = 4.0, -4.0


class FakeClock:
    def __init__(self) -> None:
        self.now = 10.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += max(0.0, seconds)


def write_recording(path: Path, samples: int, channels: int = 4, compound: bool = True) -> None:
    h5py = pytest.importorskip("h5py")
    rng = np.random.default_rng(3)
    emg = rng.normal(size=(samples, channels)).astype(np.float32)
    with h5py.File(path, "w") as f:
        if compound:
            dtype = np.dtype([("time", "f8"), ("emg", "f4", (channels,))])
            data = np.zeros(samples, dtype=dtype)
            data["time"] = np.arange(samples) / 2000
            data["emg"] = emg
            f.create_dataset("data", data=data)
        else:
            f.create_dataset("data", data=emg)


def logits_for(name: str | None) -> np.ndarray:
    row = np.full(len(GESTURES), LOW, dtype=np.float32)
    if name is not None:
        row[GESTURES.index(name)] = HIGH
    return row


def test_decoder_fires_once_on_the_rising_edge() -> None:
    d = EventDecoder(GESTURES, threshold=0.35, debounce_ms=50)
    rows = np.stack([logits_for(None), logits_for("thumb_up"), logits_for("thumb_up")])
    assert d.update(rows, [0, 5, 10]) == [EmgEvent("thumb_up", 5)]
    assert d.latest[GESTURES.index("thumb_up")] == pytest.approx(sigmoid(np.array(HIGH)))
    assert d.update(rows[:1], [15]) == []


def test_decoder_threshold_and_debounce() -> None:
    d = EventDecoder(("a",), threshold=0.5, debounce_ms=50)
    seq = [0.1, -0.1, 0.1, -0.1, 0.1]
    assert [e.t_ms for e in d.update(np.array(seq)[:, None], [0, 10, 20, 30, 40])] == [0]
    assert [e.t_ms for e in d.update(np.array([[-1.0], [1.0]]), [60, 70])] == [70]


RELEASES = ("index_release", "middle_release")


def decode(steps: list[str | None]) -> list[tuple[str, float]]:
    d = EventDecoder(GESTURES, threshold=0.35, debounce_ms=50, releases=RELEASES)
    rows = np.stack([logits_for(name) for name in steps])
    return [(e.name, e.t_ms) for e in d.update(rows, [10.0 * i for i in range(len(steps))])]


def test_debounce_drops_any_other_gesture_soon_after() -> None:
    assert decode(["index_press", None, "thumb_up"]) == [("index_press", 0.0)]
    assert decode(["index_press", None, None, None, None, "thumb_up"]) == [
        ("index_press", 0.0),
        ("thumb_up", 50.0),
    ]


def test_debounce_keeps_a_quick_release() -> None:
    assert decode(["index_press", None, "index_release"]) == [
        ("index_press", 0.0),
        ("index_release", 20.0),
    ]
    assert decode(["index_release", None, "middle_release"]) == [
        ("index_release", 0.0),
        ("middle_release", 20.0),
    ]
    assert decode(["index_release", None, "index_release"]) == [("index_release", 0.0)]


def drive(mapper: EmgMapper, events_at: dict[int, list[str]], ticks: int) -> list[Any]:
    rec = GestureRecognizer(GestureConfig(), CursorConfig())
    actions = []
    for tick in range(ticks):
        t = 10 * (tick + 1)
        events = [EmgEvent(name, t) for name in events_at.get(tick, [])]
        actions += rec.update(mapper.update(events, t), True).actions
    return actions


def kinds(actions: list[Any]) -> list[ActionType]:
    return [a.type for a in actions if a.type is not ActionType.MOVE]


def new_mapper(**gesture: Any) -> EmgMapper:
    return EmgMapper(GestureConfig(**gesture), CursorConfig(), EmgConfig())


def test_a_quick_index_tap_is_one_left_click() -> None:
    actions = drive(new_mapper(), {5: ["index_press", "index_release"]}, 30)
    assert kinds(actions) == [ActionType.LEFT_CLICK]


def test_a_long_index_press_is_a_drag() -> None:
    actions = drive(new_mapper(), {5: ["index_press"], 60: ["index_release"]}, 80)
    assert kinds(actions)[0] is ActionType.DRAG_START
    assert kinds(actions)[-1] is ActionType.DRAG_END
    assert ActionType.LEFT_CLICK not in kinds(actions)


def test_middle_press_is_one_right_click() -> None:
    actions = drive(new_mapper(), {5: ["middle_press"], 30: ["middle_release"]}, 50)
    assert kinds(actions) == [ActionType.RIGHT_CLICK]


@pytest.mark.parametrize(("name", "amount"), [("thumb_up", 1), ("thumb_down", -1)])
def test_thumb_up_and_down_scroll_one_step(name: str, amount: int) -> None:
    actions = drive(new_mapper(), {5: [name], 30: [name]}, 50)
    assert [a.amount for a in actions if a.type is ActionType.SCROLL] == [amount, amount]


def test_thumb_in_and_out_nudge_the_pointer_and_stay_on_screen() -> None:
    m = new_mapper()
    for _ in range(30):
        frame = m.update([EmgEvent("thumb_in", 0)], 0)
    assert m.x == 0.0 and frame.pointer == (CursorConfig().margin, 0.5)
    frame = m.update([EmgEvent("thumb_out", 0)], 0)
    assert m.x == pytest.approx(EmgConfig().pointer_step)
    assert frame.intent is Intent.POINT


def test_thumb_click_asks_for_pause_once() -> None:
    m = new_mapper()
    assert m.update([EmgEvent("thumb_click", 0)], 0).toggle_pause
    assert not m.update([], 10).toggle_pause


def test_scroll_needs_a_small_enough_dead_zone() -> None:
    with pytest.raises(ConfigError):
        new_mapper(scroll_gain=200.0, scroll_dead_zone=0.01)


@pytest.mark.parametrize("chunk", [10, 80, 400, 7, 1000])
def test_streaming_matches_one_pass(chunk: int) -> None:
    rng = np.random.default_rng(1)
    data = rng.normal(size=(4003, 4)).astype(np.float32)
    whole = StreamingModel(FakeSession(GESTURES))
    expected, expected_ends = whole.push(data)
    stream = StreamingModel(FakeSession(GESTURES))
    parts = [stream.push(data[i : i + chunk]) for i in range(0, len(data), chunk)]
    logits = np.concatenate([p[0] for p in parts])
    ends = np.concatenate([p[1] for p in parts])
    assert len(expected) == (len(data) - 21) // 10 + 1
    np.testing.assert_allclose(logits, expected, rtol=1e-6)
    np.testing.assert_array_equal(ends, expected_ends)


def test_model_info_reads_shapes_and_metadata() -> None:
    info = model_info(FakeSession(GESTURES, channels=16, layers=3, hidden=512))
    assert (info.channels, info.layers, info.hidden) == (16, 3, 512)
    assert (info.kernel, info.stride, info.sample_rate) == (21, 10, 2000)
    assert info.gestures == GESTURES


def test_model_info_needs_gesture_names() -> None:
    with pytest.raises(ConfigError, match="gestures"):
        model_info(FakeSession(GESTURES, meta={}))


def test_mapping_must_use_model_gestures() -> None:
    with pytest.raises(ConfigError, match="thumb_click"):
        check_mapping(EmgConfig(), GESTURES[:4])


def test_emg_config_is_validated(tmp_path: Path) -> None:
    path = tmp_path / "bad.toml"
    path.write_text('[emg]\nthreshold = 1.5\nleft_press = "thumb_up"\n', encoding="utf-8")
    with pytest.raises(ConfigError) as err:
        load_config(path)
    assert len(err.value.problems) == 2


@pytest.mark.parametrize("compound", [True, False])
def test_recording_replays_at_real_speed(tmp_path: Path, compound: bool) -> None:
    path = tmp_path / "rec.hdf5"
    write_recording(path, 500, compound=compound)
    clock = FakeClock()
    rec = EmgRecording(path, "emg", 2000, clock=clock, sleep=clock.sleep)
    rec.open()
    first, t_first = rec.read()
    assert first.shape == (10, 4)
    assert t_first == rec.time_ms(10)
    clock.now = 10.125
    second, _ = rec.read()
    assert second.shape == (240, 4)
    clock.now += 10
    assert rec.read()[0].shape == (250, 4)
    with pytest.raises(EndOfInput):
        rec.read()
    rec.close()


def test_recording_names_the_missing_field(tmp_path: Path) -> None:
    path = tmp_path / "rec.hdf5"
    write_recording(path, 50)
    rec = EmgRecording(path, "signal", 2000)
    with pytest.raises(ConfigError, match="time, emg"):
        rec.open()


def script(step: int) -> np.ndarray:
    plan = [
        (40, "index_press"),
        (60, "index_release"),
        (100, "middle_press"),
        (120, "middle_release"),
        (160, "thumb_up"),
        (200, "thumb_out"),
        (260, "thumb_click"),
    ]
    for start, name in plan:
        if start <= step < start + 5:
            return logits_for(name)
    return logits_for(None)


def test_replay_drives_the_mouse_end_to_end(tmp_path: Path) -> None:
    path = tmp_path / "rec.hdf5"
    write_recording(path, 6000)
    clock = FakeClock()
    cfg = AppConfig()
    model = StreamingModel(FakeSession(GESTURES, script=script))
    source = EmgSource(
        EmgRecording(path, "emg", 2000, clock=clock, sleep=clock.sleep),
        model,
        EventDecoder(GESTURES, cfg.emg.threshold, cfg.emg.debounce_ms),
        EmgMapper(cfg.gesture, cfg.cursor, cfg.emg),
    )
    world = World([])
    code = run_app(
        cfg,
        backend_factory=world.backend,
        display_factory=world.display,
        draw=lambda *a: None,
        source_factory=lambda c: source,
    )
    assert code == EXIT_OK
    acts = [e for e in world.events if isinstance(e, tuple) and e[0] != "move_to"]
    assert acts == [("click", "left"), ("click", "right"), ("scroll", 1)]
    xs = [e[1] for e in world.events if isinstance(e, tuple) and e[0] == "move_to"]
    assert xs[-1] > xs[0]
    assert "display.close" in world.events
    assert source.recording._file is None


def test_open_emg_source_checks_files(tmp_path: Path) -> None:
    cfg = AppConfig()
    with pytest.raises(ConfigError, match="recording not found"):
        open_emg_source(tmp_path / "none.hdf5", cfg, lambda p: FakeSession(GESTURES))
    path = tmp_path / "rec.hdf5"
    path.write_bytes(b"x")
    source = open_emg_source(path, cfg, lambda p: FakeSession(GESTURES))
    assert source.decoder.names == GESTURES
    missing = AppConfig(emg=EmgConfig(model_path=str(tmp_path / "none.onnx")))
    with pytest.raises(ModelNotFoundError):
        load_session(missing.emg.model_path)


def test_emg_replay_needs_a_recording(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--input", "emg-replay"]) == 2
    assert "--recording" in capsys.readouterr().err
