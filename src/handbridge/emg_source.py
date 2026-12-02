from __future__ import annotations

import logging
import math
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from handbridge.config import EMG_ACTIONS, AppConfig, EmgConfig
from handbridge.emg_decoder import EmgMapper, EventDecoder
from handbridge.errors import ConfigError, EndOfInput, ModelNotFoundError
from handbridge.gesture_recognizer import GestureState
from handbridge.hand_tracker import resolve_model_path
from handbridge.inputs import Tick
from handbridge.metrics import Recorder

log = logging.getLogger(__name__)

DATASET = "data"
INPUT_NAMES = ("emg", "h0", "c0")
OUTPUT_NAMES = ["logits", "h1", "c1"]
DEFAULT_KERNEL = 21
DEFAULT_STRIDE = 10
DEFAULT_SAMPLE_RATE = 2000
CANVAS = (480, 640, 3)
RECENT_EVENTS = 5


class SessionLike(Protocol):
    def get_inputs(self) -> list[Any]: ...
    def get_modelmeta(self) -> Any: ...
    def run(self, output_names: list[str], input_feed: dict[str, np.ndarray]) -> list[Any]: ...


@dataclass(frozen=True)
class ModelInfo:
    gestures: tuple[str, ...]
    channels: int
    layers: int
    hidden: int
    kernel: int
    stride: int
    sample_rate: int


def model_info(session: SessionLike) -> ModelInfo:
    shapes = {i.name: i.shape for i in session.get_inputs()}
    missing = [name for name in INPUT_NAMES if name not in shapes]
    if missing:
        raise ConfigError(f"EMG model has no input named {', '.join(missing)}")
    meta = dict(getattr(session.get_modelmeta(), "custom_metadata_map", {}) or {})
    gestures = tuple(g.strip() for g in meta.get("gestures", "").split(",") if g.strip())
    if not gestures:
        raise ConfigError("EMG model metadata has no 'gestures' list")
    channels, (layers, _, hidden) = shapes["emg"][1], shapes["h0"]
    if not all(isinstance(v, int) for v in (channels, layers, hidden)):
        raise ConfigError("EMG model inputs need fixed channel, layer and hidden sizes")
    return ModelInfo(
        gestures=gestures,
        channels=channels,
        layers=layers,
        hidden=hidden,
        kernel=int(meta.get("kernel", DEFAULT_KERNEL)),
        stride=int(meta.get("stride", DEFAULT_STRIDE)),
        sample_rate=int(meta.get("sample_rate", DEFAULT_SAMPLE_RATE)),
    )


class StreamingModel:
    def __init__(self, session: SessionLike) -> None:
        self.session = session
        self.info = model_info(session)
        self.reset()

    def reset(self) -> None:
        i = self.info
        self.h = np.zeros((i.layers, 1, i.hidden), dtype=np.float32)
        self.c = np.zeros((i.layers, 1, i.hidden), dtype=np.float32)
        self._buffer = np.zeros((0, i.channels), dtype=np.float32)
        self._offset = 0

    def push(self, samples: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        k, s = self.info.kernel, self.info.stride
        buf = np.concatenate([self._buffer, np.asarray(samples, dtype=np.float32)])
        steps = (len(buf) - k) // s + 1 if len(buf) >= k else 0
        if steps == 0:
            self._buffer = buf
            return np.zeros((0, len(self.info.gestures)), dtype=np.float32), np.zeros(0, int)
        window = np.ascontiguousarray(buf[: k + (steps - 1) * s].T[None])
        logits, self.h, self.c = self.session.run(
            OUTPUT_NAMES, {"emg": window, "h0": self.h, "c0": self.c}
        )
        out = np.asarray(logits)[0]
        expected = (steps, len(self.info.gestures))
        if out.shape != expected:
            raise ConfigError(f"EMG model gave output shape {out.shape}, expected {expected}")
        ends = self._offset + k + s * np.arange(steps)
        self._offset += steps * s
        self._buffer = buf[steps * s :]
        return out, ends


class EmgRecording:
    def __init__(
        self,
        path: Path,
        field: str,
        sample_rate: int,
        min_samples: int = DEFAULT_STRIDE,
        clock: Callable[[], float] = time.perf_counter,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.path = path
        self.field = field
        self.sample_rate = sample_rate
        self.min_samples = min_samples
        self._clock = clock
        self._sleep = sleep
        self._file: Any = None
        self._data: Any = None
        self.total = 0
        self.position = 0
        self.start_s = 0.0

    def open(self) -> None:
        import h5py

        if not self.path.is_file():
            raise ConfigError(f"EMG recording not found: {self.path}")
        self._file = h5py.File(self.path, "r")
        if DATASET not in self._file:
            self.close()
            raise ConfigError(f"{self.path} has no '{DATASET}' dataset")
        data = self._file[DATASET]
        names = data.dtype.names
        if names is not None and self.field not in names:
            self.close()
            raise ConfigError(
                f"'{DATASET}' in {self.path} has no field {self.field!r}; "
                f"fields are {', '.join(names)}. Set emg.emg_field."
            )
        self._data = data.fields(self.field) if names is not None else data
        self.total = len(data)
        self.position = 0
        self.start_s = self._clock()

    def time_ms(self, sample: int | float) -> int:
        return int(self.sample_ms(sample))

    def sample_ms(self, sample: int | float) -> float:
        return (self.start_s + sample / self.sample_rate) * 1000

    def read(self) -> tuple[np.ndarray, int]:
        if self._data is None or self.position >= self.total:
            raise EndOfInput(str(self.path))
        due = math.floor((self._clock() - self.start_s) * self.sample_rate)
        if due < self.position + self.min_samples:
            due = self.position + self.min_samples
            self._sleep(self.start_s + due / self.sample_rate - self._clock())
        due = min(due, self.total)
        samples = np.asarray(self._data[self.position : due], dtype=np.float32)
        self.position = due
        return samples.reshape(len(samples), -1), self.time_ms(due)

    def close(self) -> None:
        file, self._file, self._data = self._file, None, None
        if file is not None:
            file.close()


class EmgSource:
    def __init__(
        self,
        recording: EmgRecording,
        model: StreamingModel,
        decoder: EventDecoder,
        mapper: EmgMapper,
    ) -> None:
        self.recording = recording
        self.model = model
        self.decoder = decoder
        self.mapper = mapper
        self.recent: deque[str] = deque(maxlen=RECENT_EVENTS)

    def start(self) -> None:
        self.recording.open()
        self.model.reset()

    def next_frame(self, state: GestureState, metrics: Recorder) -> Tick:
        with metrics.time("capture"):
            samples, t_ms = self.recording.read()
        with metrics.time("inference"):
            logits, ends = self.model.push(samples)
            times = [self.recording.sample_ms(end - 1) for end in ends]
            events = self.decoder.update(logits, times)
            frame = self.mapper.update(events, t_ms)
        for event in events:
            seconds = (event.t_ms / 1000) - self.recording.start_s
            self.recent.appendleft(f"{seconds:7.2f} s  {event.name}")
        names = self.decoder.names
        return Tick(
            image=np.zeros(CANVAS, dtype=np.uint8),
            frame=frame,
            t_ms=t_ms,
            bars=tuple(zip(names, (float(p) for p in self.decoder.latest), strict=True)),
            notes=tuple(self.recent),
        )

    def close(self) -> None:
        self.recording.close()


def check_mapping(emg: EmgConfig, gestures: tuple[str, ...]) -> None:
    unknown = [
        f"emg.{key} = {getattr(emg, key)!r}"
        for key in EMG_ACTIONS
        if getattr(emg, key) and getattr(emg, key) not in gestures
    ]
    if unknown:
        raise ConfigError(
            [f"{u} is not a gesture of the EMG model ({', '.join(gestures)})" for u in unknown]
        )


def load_session(path: str) -> SessionLike:
    model = resolve_model_path(path)
    if not model.is_file() or model.stat().st_size == 0:
        raise ModelNotFoundError(
            f"EMG model not found or empty: {model}. "
            "See the README section 'Two inputs' for the model file the app expects."
        )
    import onnxruntime

    session: SessionLike = onnxruntime.InferenceSession(
        str(model), providers=["CPUExecutionProvider"]
    )
    return session


def open_emg_source(
    recording: Path,
    cfg: AppConfig,
    session_factory: Callable[[str], SessionLike] = load_session,
) -> EmgSource:
    if not recording.is_file():
        raise ConfigError(f"EMG recording not found: {recording}")
    model = StreamingModel(session_factory(cfg.emg.model_path))
    info = model.info
    check_mapping(cfg.emg, info.gestures)
    log.info(
        "EMG model: %d channels at %d Hz, %d gestures, kernel %d, stride %d",
        info.channels,
        info.sample_rate,
        len(info.gestures),
        info.kernel,
        info.stride,
    )
    return EmgSource(
        EmgRecording(recording, cfg.emg.emg_field, info.sample_rate, info.stride),
        model,
        EventDecoder(
            info.gestures,
            cfg.emg.threshold,
            cfg.emg.debounce_ms,
            (cfg.emg.left_release, cfg.emg.right_release),
        ),
        EmgMapper(cfg.gesture, cfg.cursor, cfg.emg),
    )
