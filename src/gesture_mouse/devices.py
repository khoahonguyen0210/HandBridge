from __future__ import annotations

import logging
from collections import Counter
from enum import Enum
from typing import Protocol

from gesture_mouse.config import DeviceConfig, GestureConfig
from gesture_mouse.errors import ConfigError
from gesture_mouse.geometry import Pose, classify_pose
from gesture_mouse.gesture_recognizer import HandObservation

log = logging.getLogger(__name__)


class DeviceAction(Enum):
    LIGHT_ON = "light_on"
    LIGHT_OFF = "light_off"
    BRIGHTNESS_UP = "brightness_up"
    BRIGHTNESS_DOWN = "brightness_down"


class DeviceBackend(Protocol):
    def send(self, action: DeviceAction) -> None: ...
    def close(self) -> None: ...


class DryRunDeviceBackend:
    def __init__(self) -> None:
        self.counts: Counter[DeviceAction] = Counter()

    def send(self, action: DeviceAction) -> None:
        self.counts[action] += 1
        log.info("Device action (dry run): %s", action.value)

    def close(self) -> None:
        pass


def make_device_backend(cfg: DeviceConfig) -> DeviceBackend:
    if cfg.backend == "dry_run":
        return DryRunDeviceBackend()
    raise ConfigError(f"devices.backend {cfg.backend!r} is not available")


def device_pose(pose: Pose, cfg: GestureConfig) -> str | None:
    fingers = (pose.index_ext, pose.middle_ext, pose.ring_ext, pose.pinky_ext)
    near_left = pose.index_can_pinch and pose.ratio_ti <= cfg.pinch_off
    near_right = pose.middle_can_pinch and pose.ratio_tm <= cfg.pinch_off
    if near_left or near_right:
        return None
    if all(fingers):
        return "open_palm"
    if not any(fingers):
        return "fist"
    if fingers == (True, True, True, False):
        return "three_fingers"
    if fingers == (False, False, False, True):
        return "pinky"
    return None


def pose_actions(cfg: DeviceConfig) -> dict[str, DeviceAction]:
    pairs = {
        cfg.light_on_pose: DeviceAction.LIGHT_ON,
        cfg.light_off_pose: DeviceAction.LIGHT_OFF,
        cfg.brightness_up_pose: DeviceAction.BRIGHTNESS_UP,
        cfg.brightness_down_pose: DeviceAction.BRIGHTNESS_DOWN,
    }
    return {pose: action for pose, action in pairs.items() if pose}


class DeviceGestures:
    def __init__(self, cfg: DeviceConfig, gesture: GestureConfig) -> None:
        self.cfg = cfg
        self.gesture = gesture
        self.actions = pose_actions(cfg)
        self._held: DeviceAction | None = None
        self._since = 0
        self._fired = False
        self._last_fired_ms: int | None = None

    def reset(self) -> None:
        self._held = None
        self._fired = False

    def update(self, obs: HandObservation | None, t_ms: int, enabled: bool) -> DeviceAction | None:
        if not enabled or obs is None:
            self.reset()
            return None
        name = device_pose(classify_pose(obs.landmarks, self.gesture), self.gesture)
        action = self.actions.get(name) if name else None
        if action is None:
            self.reset()
            return None
        if action is not self._held:
            self._held, self._since, self._fired = action, t_ms, False
            return None
        if self._fired or t_ms - self._since < self.cfg.hold_ms:
            return None
        last = self._last_fired_ms
        if last is not None and t_ms - last < self.cfg.cooldown_ms:
            return None
        self._fired = True
        self._last_fired_ms = t_ms
        return action


class DeviceController:
    def __init__(self, backend: DeviceBackend) -> None:
        self.backend = backend
        self.sent: Counter[DeviceAction] = Counter()
        self.errors = 0

    def apply(self, action: DeviceAction) -> bool:
        if not isinstance(action, DeviceAction):
            raise ValueError(f"not an allowed device action: {action!r}")
        try:
            self.backend.send(action)
        except Exception as exc:
            self.errors += 1
            log.error("Device action %s failed: %s", action.value, exc)
            return False
        self.sent[action] += 1
        return True

    def close(self) -> None:
        self.backend.close()
