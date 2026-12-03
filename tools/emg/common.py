from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import h5py
import numpy as np
import torch
from generic_neuromotor_interface.constants import EMG_SAMPLE_RATE, GestureType
from generic_neuromotor_interface.networks import DiscreteGesturesArchitecture
from torch import nn

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from handbridge.emg_source import StreamingModel  # noqa: E402

GESTURES = tuple(g.name for g in GestureType)
OUT_DIR = ROOT / "output" / "emg"
MODEL_DIR = ROOT / "models" / "emg"
DEFAULT_CHECKPOINT = Path("~/emg_models/discrete_gestures/model_checkpoint.ckpt")
DEFAULT_DATA = Path("~/emg_data")


def load_network(checkpoint: Path) -> DiscreteGesturesArchitecture:
    state = torch.load(checkpoint.expanduser(), map_location="cpu", weights_only=False)
    weights = {
        key.removeprefix("network."): value
        for key, value in state["state_dict"].items()
        if key.startswith("network.")
    }
    net = DiscreteGesturesArchitecture(output_channels=len(GESTURES))
    net.load_state_dict(weights, strict=True)
    return net.eval()


class StreamingGestures(nn.Module):
    def __init__(self, net: DiscreteGesturesArchitecture) -> None:
        super().__init__()
        self.net = net.eval()

    def forward(
        self, emg: torch.Tensor, h0: torch.Tensor, c0: torch.Tensor
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        n = self.net
        x = n.relu(n.conv_layer(n.compression(emg)))
        x = n.post_conv_layer_norm(x.transpose(1, 2))
        x, (h1, c1) = n.lstm(x, (h0, c0))
        return n.projection(n.post_lstm_layer_norm(x)), h1, c1


def metadata(net: DiscreteGesturesArchitecture) -> dict[str, str]:
    return {
        "gestures": ",".join(GESTURES),
        "kernel": str(net.left_context + 1),
        "stride": str(net.stride),
        "sample_rate": str(EMG_SAMPLE_RATE),
    }


def state_shape(net: DiscreteGesturesArchitecture) -> list[int]:
    return [net.lstm_num_layers, 1, net.lstm_hidden_size]


class TorchSession:
    def __init__(self, net: DiscreteGesturesArchitecture) -> None:
        self.net = net
        self.stream = StreamingGestures(net)

    def get_inputs(self) -> list[Any]:
        channels = self.net.conv_layer.in_channels
        return [
            SimpleNamespace(name="emg", shape=[1, channels, "time"]),
            SimpleNamespace(name="h0", shape=state_shape(self.net)),
            SimpleNamespace(name="c0", shape=state_shape(self.net)),
        ]

    def get_modelmeta(self) -> Any:
        return SimpleNamespace(custom_metadata_map=metadata(self.net))

    def run(self, output_names: list[str], feed: dict[str, np.ndarray]) -> list[np.ndarray]:
        with torch.no_grad():
            out = self.stream(*(torch.from_numpy(feed[name]) for name in ("emg", "h0", "c0")))
        return [t.numpy() for t in out]


def offline_logits(net: DiscreteGesturesArchitecture, emg: np.ndarray) -> np.ndarray:
    with torch.no_grad():
        return net(torch.from_numpy(np.ascontiguousarray(emg.T))[None])[0].T.numpy()


def stream_logits(session: Any, emg: np.ndarray, chunk: int) -> np.ndarray:
    model = StreamingModel(session)
    parts = [model.push(emg[i : i + chunk])[0] for i in range(0, len(emg), chunk)]
    return np.concatenate(parts)


def recordings(data_dir: Path) -> list[Path]:
    paths = sorted(data_dir.expanduser().glob("discrete_gestures_user_*.hdf5"))
    if not paths:
        raise SystemExit(f"No discrete_gestures recordings in {data_dir}")
    return paths


def read_emg(path: Path, seconds: float | None = None) -> tuple[np.ndarray, np.ndarray]:
    with h5py.File(path, "r") as f:
        data = f["data"]
        stop = len(data) if seconds is None else min(len(data), int(seconds * EMG_SAMPLE_RATE))
        part = data[:stop]
    return np.asarray(part["emg"], dtype=np.float32), np.asarray(part["time"])


def save_json(name: str, result: dict[str, Any]) -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / name
    path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return path
