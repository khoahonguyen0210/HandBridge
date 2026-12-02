from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

from gesture_mouse.emg_source import SessionLike, StreamingModel, load_session
from gesture_mouse.errors import GestureMouseError
from gesture_mouse.metrics import machine_record, summarize

OUT_DIR = Path(__file__).resolve().parent.parent / "output" / "benchmarks"
DIGITS = 4


def time_chunks(
    session: SessionLike,
    chunk: int,
    warmup: int,
    runs: int,
    clock: Callable[[], float] = time.perf_counter,
    seed: int = 0,
) -> dict[str, Any]:
    model = StreamingModel(session)
    info = model.info
    rng = np.random.default_rng(seed)
    data = rng.normal(size=(chunk * (warmup + runs) + info.kernel, info.channels))
    samples = data.astype(np.float32)
    model.push(samples[: info.kernel - 1])
    start = info.kernel - 1
    times: list[float] = []
    for i in range(warmup + runs):
        part = samples[start + i * chunk : start + (i + 1) * chunk]
        began = clock()
        model.push(part)
        if i >= warmup:
            times.append((clock() - began) * 1000.0)
    chunk_ms = 1000.0 * chunk / info.sample_rate
    stats = summarize(times)
    return {
        "chunk_samples": chunk,
        "chunk_ms": chunk_ms,
        "warmup": warmup,
        "runs": runs,
        "compute_ms": {k: round(v, DIGITS) for k, v in stats.items()},
        "real_time_factor": {
            "p50": round(stats["p50"] / chunk_ms, DIGITS),
            "p95": round(stats["p95"] / chunk_ms, DIGITS),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Time the EMG model in ONNX Runtime.")
    parser.add_argument(
        "--model",
        nargs="+",
        default=["models/emg/discrete_gestures.onnx"],
        help="one or more ONNX files, for example the FP32 and the INT8 copy",
    )
    parser.add_argument("--chunk", type=int, nargs="+", default=[20, 80], help="samples per call")
    parser.add_argument("--warmup", type=int, default=100)
    parser.add_argument("--runs", type=int, default=2000)
    parser.add_argument("--note", default="", help="conditions: power, other programs")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if min(args.chunk) <= 0 or args.runs <= 0 or args.warmup < 0:
        print("--chunk and --runs must be greater than 0", file=sys.stderr)
        return 2

    results = []
    for path in args.model:
        try:
            session = load_session(path)
        except GestureMouseError as exc:
            print(exc, file=sys.stderr)
            return 2
        size = Path(path).stat().st_size
        for chunk in args.chunk:
            row = {"model": path, "size_mb": round(size / 1e6, 3)}
            row.update(time_chunks(session, chunk, args.warmup, args.runs))
            results.append(row)
            c, r = row["compute_ms"], row["real_time_factor"]
            print(
                f"{Path(path).name:<32}{chunk:>6} samples  p50 {c['p50']:.3f} ms  "
                f"p95 {c['p95']:.3f} ms  p99 {c['p99']:.3f} ms  real-time factor {r['p95']:.3f}"
            )

    import onnxruntime

    result = {
        "date": datetime.now().isoformat(timespec="seconds"),
        "note": args.note,
        "measure": "ONNX Runtime CPU time per call, with conv context and LSTM state carried",
        "input": "random normal samples; timing does not depend on the values",
        "machine": machine_record(),
        "onnxruntime": onnxruntime.__version__,
        "results": results,
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = args.output or OUT_DIR / f"emg-{datetime.now():%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"Saved {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
