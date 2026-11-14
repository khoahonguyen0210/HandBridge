from __future__ import annotations

from pathlib import Path

import pytest

from fakes import World
from gesture_mouse.config import AppConfig, DeviceConfig, GestureConfig, load_config
from gesture_mouse.devices import (
    DeviceAction,
    DeviceController,
    DeviceGestures,
    DryRunDeviceBackend,
    device_pose,
    make_device_backend,
)
from gesture_mouse.errors import ConfigError
from gesture_mouse.geometry import classify_pose
from helpers import make_hand

G = GestureConfig()
CFG = DeviceConfig(enabled=True, hold_ms=1000, cooldown_ms=2000)
OPEN = make_hand("open")
FIST = make_hand("fist")


class RecordingBackend:
    def __init__(self, fail: bool = False) -> None:
        self.sent: list[DeviceAction] = []
        self.calls = 0
        self.fail = fail
        self.closed = False

    def send(self, action: DeviceAction) -> None:
        self.calls += 1
        if self.fail:
            raise OSError("light not reachable")
        self.sent.append(action)

    def close(self) -> None:
        self.closed = True


def feed(gestures: DeviceGestures, hand: object, start: int, end: int, enabled: bool = True):
    out = []
    for t in range(start, end, 33):
        action = gestures.update(hand, t, enabled)  # type: ignore[arg-type]
        if action is not None:
            out.append((t, action))
    return out


@pytest.mark.parametrize(
    ("pose", "name"),
    [
        ("open", "open_palm"),
        ("fist", "fist"),
        ("three_fingers", "three_fingers"),
        ("pinky", "pinky"),
        ("point", None),
        ("two_finger", None),
        ("pinch_left", None),
    ],
)
def test_device_poses(pose: str, name: str | None) -> None:
    assert device_pose(classify_pose(make_hand(pose).landmarks, G), G) == name


def test_one_held_gesture_gives_exactly_one_action() -> None:
    fired = feed(DeviceGestures(CFG, G), OPEN, 0, 6000)
    assert [a for _, a in fired] == [DeviceAction.LIGHT_ON]
    assert fired[0][0] >= 1000


def test_a_short_hold_gives_nothing() -> None:
    gestures = DeviceGestures(CFG, G)
    assert feed(gestures, OPEN, 0, 900) == []
    assert feed(gestures, None, 900, 1000) == []
    assert feed(gestures, OPEN, 1000, 1900) == []


def test_cooldown_blocks_a_quick_repeat() -> None:
    gestures = DeviceGestures(CFG, G)
    first = feed(gestures, OPEN, 0, 1100)
    feed(gestures, None, 1100, 1200)
    second = feed(gestures, FIST, 1200, 2900)
    assert len(first) == 1 and second == []
    later = feed(gestures, FIST, 2900, 3500)
    assert [a for _, a in later] == [DeviceAction.LIGHT_OFF]


def test_pause_blocks_actions_and_restarts_the_hold() -> None:
    gestures = DeviceGestures(CFG, G)
    assert feed(gestures, OPEN, 0, 3000, enabled=False) == []
    fired = feed(gestures, OPEN, 3000, 5000)
    assert fired and fired[0][0] >= 4000


def test_unmapped_pose_does_nothing() -> None:
    cfg = DeviceConfig(enabled=True, light_on_pose="", hold_ms=10)
    assert feed(DeviceGestures(cfg, G), OPEN, 0, 2000) == []


def test_controller_rejects_unknown_actions() -> None:
    backend = RecordingBackend()
    controller = DeviceController(backend)
    with pytest.raises(ValueError, match="not an allowed device action"):
        controller.apply("unlock_door")  # type: ignore[arg-type]
    assert backend.calls == 0


def test_backend_errors_are_logged_once_and_not_retried(caplog: pytest.LogCaptureFixture) -> None:
    backend = RecordingBackend(fail=True)
    controller = DeviceController(backend)
    assert controller.apply(DeviceAction.LIGHT_ON) is False
    assert backend.calls == 1 and controller.errors == 1
    assert "light not reachable" in caplog.text


def test_dry_run_backend_counts_actions() -> None:
    backend = make_device_backend(DeviceConfig())
    assert isinstance(backend, DryRunDeviceBackend)
    DeviceController(backend).apply(DeviceAction.BRIGHTNESS_UP)
    assert backend.counts[DeviceAction.BRIGHTNESS_UP] == 1


@pytest.mark.parametrize(
    ("override", "problem"),
    [
        ({"backend": "matter"}, "devices.backend"),
        ({"hold_ms": 0}, "hold_ms"),
        ({"cooldown_ms": -1}, "cooldown_ms"),
        ({"light_on_pose": "wave"}, "light_on_pose"),
        ({"light_off_pose": "open_palm"}, "different pose"),
    ],
)
def test_device_config_is_checked(override: dict[str, object], problem: str) -> None:
    with pytest.raises(ConfigError, match=problem):
        load_config(overrides={"devices": override})


def test_app_sends_one_action_for_a_held_pose() -> None:
    backend = RecordingBackend()
    world = World([OPEN] * 60)
    cfg = AppConfig(devices=DeviceConfig(enabled=True, hold_ms=500))
    from gesture_mouse.app import run_app

    code = run_app(
        cfg,
        camera_factory=world.camera,
        tracker_factory=world.tracker,
        backend_factory=world.backend,
        display_factory=world.display,
        draw=lambda *a: None,
        max_frames=60,
        device_factory=lambda c: backend,
    )
    assert code == 0
    assert backend.sent == [DeviceAction.LIGHT_ON]
    assert backend.closed


def test_devices_are_off_by_default() -> None:
    made: list[object] = []
    world = World([OPEN] * 60)
    from gesture_mouse.app import run_app

    run_app(
        AppConfig(),
        camera_factory=world.camera,
        tracker_factory=world.tracker,
        backend_factory=world.backend,
        display_factory=world.display,
        draw=lambda *a: None,
        max_frames=60,
        device_factory=lambda c: made.append(c) or RecordingBackend(),
    )
    assert made == []


def test_device_module_imports_no_network_or_process_library() -> None:
    import ast

    import gesture_mouse.devices as devices

    tree = ast.parse(Path(devices.__file__).read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    assert not names & {"socket", "http", "urllib", "requests", "subprocess", "os", "asyncio"}
