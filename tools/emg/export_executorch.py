from __future__ import annotations

import argparse
import sys
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import torch
from common import (
    DEFAULT_CHECKPOINT,
    DEFAULT_DATA,
    MODEL_DIR,
    ROOT,
    StreamingGestures,
    StreamingModel,
    TorchSession,
    load_network,
    metadata,
    read_emg,
    recordings,
    save_json,
    state_shape,
)

sys.path.insert(0, str(ROOT / "scripts"))

from emg_benchmark import time_chunks  # noqa: E402
from handbridge.metrics import machine_record  # noqa: E402

LIMIT = 1e-3


def export(net: torch.nn.Module, chunk: int, path: Path) -> None:
    from executorch.backends.xnnpack.partition.xnnpack_partitioner import XnnpackPartitioner
    from executorch.exir import to_edge_transform_and_lower

    shape = state_shape(net)
    window = chunk + net.left_context + 1 - net.stride
    sample = (
        torch.zeros(1, net.conv_layer.in_channels, window),
        torch.zeros(*shape),
        torch.zeros(*shape),
    )
    program = torch.export.export(StreamingGestures(net), sample)
    lowered = to_edge_transform_and_lower(program, partitioner=[XnnpackPartitioner()])
    path.write_bytes(lowered.to_executorch().buffer)


class PteSession:
    def __init__(self, path: Path, session: TorchSession) -> None:
        from executorch.runtime import Runtime

        self.method = Runtime.get().load_program(path).load_method("forward")
        self.session = session

    def get_inputs(self) -> list[Any]:
        return self.session.get_inputs()

    def get_modelmeta(self) -> Any:
        return self.session.get_modelmeta()

    def run(self, output_names: list[str], feed: dict[str, np.ndarray]) -> list[np.ndarray]:
        inputs = [torch.from_numpy(feed[name]) for name in ("emg", "h0", "c0")]
        return [t.numpy() for t in self.method.execute(inputs)]


def main() -> int:
    parser = argparse.ArgumentParser(description="Export the streaming model to ExecuTorch.")
    parser.add_argument("--checkpoint", type=Path, default=DEFAULT_CHECKPOINT)
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--chunk", type=int, default=80, help="fixed samples per call")
    parser.add_argument("--seconds", type=float, default=60.0)
    parser.add_argument("--warmup", type=int, default=100)
    parser.add_argument("--runs", type=int, default=2000)
    args = parser.parse_args()

    net = load_network(args.checkpoint)
    if args.chunk % net.stride:
        raise SystemExit(f"--chunk must be a multiple of the stride ({net.stride})")
    path = MODEL_DIR / f"discrete_gestures_{args.chunk}.pte"
    path.parent.mkdir(parents=True, exist_ok=True)
    result: dict[str, Any] = {
        "date": datetime.now().isoformat(timespec="seconds"),
        "torch": torch.__version__,
        "machine": machine_record(),
        "chunk_samples": args.chunk,
        "metadata": metadata(net),
        "limit": LIMIT,
    }
    steps = [("export and lower with XNNPACK", lambda: export(net, args.chunk, path))]
    rows: list[dict[str, Any]] = []

    def fixed_stream(session: Any, emg: np.ndarray) -> np.ndarray:
        model = StreamingModel(session)
        model.push(emg[: net.left_context])
        rest = emg[net.left_context :]
        rest = rest[: (len(rest) // args.chunk) * args.chunk]
        parts = [model.push(rest[i : i + args.chunk])[0] for i in range(0, len(rest), args.chunk)]
        return np.concatenate(parts)

    def compare() -> None:
        for rec in recordings(args.data):
            emg, _ = read_emg(rec, args.seconds)
            reference = fixed_stream(TorchSession(net), emg)
            got = fixed_stream(PteSession(path, TorchSession(net)), emg)
            diff = float(np.abs(got - reference).max())
            rows.append({"recording": rec.name, "max_abs_diff": diff})
            print(f"{rec.name}  max diff {diff:.2e}")

    steps.append(("run with the ExecuTorch runtime and compare", compare))
    timing: dict[str, Any] = {}

    def time_both() -> None:
        sessions = {
            "executorch_xnnpack": PteSession(path, TorchSession(net)),
            "pytorch_eager": TorchSession(net),
        }
        for name, session in sessions.items():
            row = time_chunks(session, args.chunk, args.warmup, args.runs)
            timing[name] = row
            c = row["compute_ms"]
            print(f"{name:<20} p50 {c['p50']:.3f} ms  p95 {c['p95']:.3f} ms")

    steps.append(("time ExecuTorch and PyTorch", time_both))
    errors = []
    for name, step in steps:
        try:
            step()
            print(f"OK    {name}")
        except Exception as exc:
            errors.append({"step": name, "error": f"{type(exc).__name__}: {exc}"})
            print(f"FAIL  {name}\n{traceback.format_exc(limit=3)}")
            break
    if path.exists():
        result["pte_bytes"] = path.stat().st_size
    result["errors"] = errors
    result["results"] = rows
    result["timing"] = timing
    result["torch_threads"] = torch.get_num_threads()
    result["passed"] = not errors and all(r["max_abs_diff"] < LIMIT for r in rows)
    out = save_json(f"executorch_check_{args.chunk}.json", result)
    print(f"{'PASS' if result['passed'] else 'FAIL'}. Saved {out}")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
