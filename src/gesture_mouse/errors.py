from __future__ import annotations


class GestureMouseError(Exception):
    pass


class ConfigError(GestureMouseError):
    def __init__(self, problems: list[str] | str) -> None:
        self.problems = [problems] if isinstance(problems, str) else list(problems)
        lines = "\n".join(f"  - {p}" for p in self.problems)
        super().__init__(f"Invalid configuration:\n{lines}")


class CameraOpenError(GestureMouseError):
    pass


class CameraLostError(GestureMouseError):
    pass


class ModelNotFoundError(GestureMouseError):
    pass


class InputControlError(GestureMouseError):
    pass


class EndOfInput(GestureMouseError):
    pass
