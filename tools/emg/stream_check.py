from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path

import numpy as np
from common import (
    DEFAULT_CHECKPOINT,
    DEFAULT_DATA,
    TorchSession,
    load_network,
    offline_logits,
    read_emg,
    recordings,
    save_json,
    stream_logits,
)

LIMIT = 1e-4


def main() -> int:
    parser = argparse.ArgumentParser(description="Check streaming output against one pass.")
    parser.add_argument("--checkpoint", type=Path, default=DEFAULT_CHECKPOINT)
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--chunks", type=int, nargs="+", default=[10, 80, 400])
    parser.add_argument("--seconds", type=float, default=60.0, help="seconds of each recording")
    args = parser.parse_args()

    net = load_network(args.checkpoint)
    rows = []
    for path in recordings(args.data):
        emg, _ = read_emg(path, args.seconds)
        offline = offline_logits(net, emg)
        for chunk in args.chunks:
            streamed = stream_logits(TorchSession(net), emg, chunk)
            diff = float(np.abs(streamed - offline).max())
            rows.append(
                {
                    "recording": path.name,
                    "chunk_samples": chunk,
                    "steps": len(offline),
                    "same_steps": len(streamed) == len(offline),
                    "max_abs_diff": diff,
                }
            )
            print(f"{path.name}  chunk {chunk:>4}  steps {len(streamed)}  max diff {diff:.2e}")
    passed = all(r["same_steps"] and r["max_abs_diff"] < LIMIT for r in rows)
    out = save_json(
        "stream_check.json",
        {
            "date": datetime.now().isoformat(timespec="seconds"),
            "measure": "largest difference in logits, streaming vs one pass, PyTorch eager",
            "seconds_per_recording": args.seconds,
            "limit": LIMIT,
            "passed": passed,
            "results": rows,
        },
    )
    print(f"{'PASS' if passed else 'FAIL'} (limit {LIMIT}). Saved {out}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
