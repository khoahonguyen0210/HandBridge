from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path

import numpy as np
import onnx
import onnxruntime
import torch
from common import (
    DEFAULT_CHECKPOINT,
    DEFAULT_DATA,
    MODEL_DIR,
    StreamingGestures,
    TorchSession,
    load_network,
    metadata,
    read_emg,
    recordings,
    save_json,
    state_shape,
    stream_logits,
)
from onnxruntime.quantization import QuantType, quantize_dynamic

LIMIT = 1e-4
OPSET = 17


def export(net: torch.nn.Module, path: Path) -> None:
    channels = net.conv_layer.in_channels
    shape = state_shape(net)
    sample = (torch.zeros(1, channels, 91), torch.zeros(*shape), torch.zeros(*shape))
    torch.onnx.export(
        StreamingGestures(net),
        sample,
        str(path),
        input_names=["emg", "h0", "c0"],
        output_names=["logits", "h1", "c1"],
        dynamic_axes={"emg": {2: "time"}, "logits": {1: "steps"}},
        opset_version=OPSET,
    )
    model = onnx.load(str(path))
    for key, value in metadata(net).items():
        model.metadata_props.add(key=key, value=value)
    onnx.checker.check_model(model)
    onnx.save(model, str(path))


def ort_session(path: Path) -> onnxruntime.InferenceSession:
    return onnxruntime.InferenceSession(str(path), providers=["CPUExecutionProvider"])


def main() -> int:
    parser = argparse.ArgumentParser(description="Export the streaming model to ONNX.")
    parser.add_argument("--checkpoint", type=Path, default=DEFAULT_CHECKPOINT)
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--output", type=Path, default=MODEL_DIR / "discrete_gestures.onnx")
    parser.add_argument("--chunks", type=int, nargs="+", default=[10, 80, 400])
    parser.add_argument("--seconds", type=float, default=60.0)
    parser.add_argument("--int8", action="store_true", help="also write a dynamic INT8 copy")
    args = parser.parse_args()

    net = load_network(args.checkpoint)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    export(net, args.output)
    files = {"fp32": args.output}
    if args.int8:
        files["int8"] = args.output.with_suffix(".int8.onnx")
        quantize_dynamic(str(args.output), str(files["int8"]), weight_type=QuantType.QInt8)

    rows = []
    for path in recordings(args.data):
        emg, _ = read_emg(path, args.seconds)
        for chunk in args.chunks:
            reference = stream_logits(TorchSession(net), emg, chunk)
            for kind, file in files.items():
                got = stream_logits(ort_session(file), emg, chunk)
                diff = float(np.abs(got - reference).max())
                rows.append(
                    {
                        "model": kind,
                        "recording": path.name,
                        "chunk_samples": chunk,
                        "max_abs_diff": diff,
                    }
                )
                print(f"{kind}  {path.name}  chunk {chunk:>4}  max diff {diff:.2e}")
    fp32 = [r for r in rows if r["model"] == "fp32"]
    passed = all(r["max_abs_diff"] < LIMIT for r in fp32)
    out = save_json(
        "onnx_check.json",
        {
            "date": datetime.now().isoformat(timespec="seconds"),
            "measure": "largest difference in logits, ONNX Runtime vs PyTorch, both streaming",
            "torch": torch.__version__,
            "onnxruntime": onnxruntime.__version__,
            "opset": OPSET,
            "seconds_per_recording": args.seconds,
            "limit_fp32": LIMIT,
            "passed": passed,
            "files": {k: {"path": v.name, "bytes": v.stat().st_size} for k, v in files.items()},
            "results": rows,
        },
    )
    for kind, file in files.items():
        print(f"{kind}: {file} ({file.stat().st_size / 1e6:.1f} MB)")
    print(f"{'PASS' if passed else 'FAIL'} (FP32 limit {LIMIT}). Saved {out}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
