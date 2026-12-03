from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

import torch
from common import DEFAULT_CHECKPOINT, ROOT, TorchSession, load_network, save_json

sys.path.insert(0, str(ROOT / "scripts"))

from emg_benchmark import time_chunks  # noqa: E402
from handbridge.metrics import machine_record  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Time the EMG model in PyTorch eager mode.")
    parser.add_argument("--checkpoint", type=Path, default=DEFAULT_CHECKPOINT)
    parser.add_argument("--chunk", type=int, nargs="+", default=[20, 80])
    parser.add_argument("--warmup", type=int, default=100)
    parser.add_argument("--runs", type=int, default=2000)
    parser.add_argument("--threads", type=int, default=0, help="0 keeps the PyTorch default")
    args = parser.parse_args()

    if args.threads:
        torch.set_num_threads(args.threads)
    session = TorchSession(load_network(args.checkpoint))
    results = []
    for chunk in args.chunk:
        row = time_chunks(session, chunk, args.warmup, args.runs)
        results.append(row)
        c = row["compute_ms"]
        print(f"chunk {chunk:>4}  p50 {c['p50']:.3f} ms  p95 {c['p95']:.3f} ms")
    out = save_json(
        "benchmark_torch.json",
        {
            "date": datetime.now().isoformat(timespec="seconds"),
            "measure": "PyTorch eager CPU time per call, with conv context and LSTM state carried",
            "torch": torch.__version__,
            "threads": torch.get_num_threads(),
            "machine": machine_record(),
            "results": results,
        },
    )
    print(f"Saved {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
