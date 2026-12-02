from __future__ import annotations


class HandBridgeError(Exception):
    pass


class ConfigError(HandBridgeError):
    def __init__(self, problems: list[str] | str) -> None:
        self.problems = [problems] if isinstance(problems, str) else list(problems)
        lines = "\n".join(f"  - {p}" for p in self.problems)
        super().__init__(f"Invalid configuration:\n{lines}")


class CameraOpenError(HandBridgeError):
    pass


class CameraLostError(HandBridgeError):
    pass


class ModelNotFoundError(HandBridgeError):
    pass


class InputControlError(HandBridgeError):
    pass


class EndOfInput(HandBridgeError):
    pass
