from __future__ import annotations

import argparse
import dataclasses
import itertools
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from gesture_mouse.config import DELEGATES, RUNNING_MODES, AppConfig, load_config, validate
from gesture_mouse.errors import ConfigError, GestureMouseError
from gesture_mouse.hand_tracker import HandTracker, create_tracker, resolve_model_path
from gesture_mouse.metrics import machine_record
from gesture_mouse.replay import load_labels, parse_size, run_set

ROOT = Path(__file__).resolve().parent.parent
CLIP_DIR = ROOT / "output" / "clips"
OUT_DIR = ROOT / "output" / "replay"


def make_tracker(cfg: AppConfig) -> HandTracker:
    return create_tracker(cfg.tracker)


def variants(
    cfg: AppConfig, modes: list[str], delegates: list[str], models: list[str]
) -> list[AppConfig]:
    out = []
    t = cfg.tracker
    for mode, delegate, model in itertools.product(
        modes or [t.running_mode], delegates or [t.delegate], models or [t.model_path]
    ):
        tracker = dataclasses.replace(t, running_mode=mode, delegate=delegate, model_path=model)
        out.append(dataclasses.replace(cfg, tracker=tracker))
    return out


def variant_name(cfg: AppConfig, size: tuple[int, int] | None) -> str:
    t = cfg.tracker
    res = f"{size[0]}x{size[1]}" if size else "recorded"
    return f"{t.running_mode}/{t.delegate}/{Path(t.model_path).stem}/{res}"


def model_bytes(path: str) -> int | None:
    model = resolve_model_path(path)
    return model.stat().st_size if model.is_file() else None


def describe(run: dict[str, Any]) -> str:
    acc = run["accuracy"]
    age = run["stages_ms"]["frame_age"]
    return (
        f"{run['variant']:<34}{run['repeat']:>4}{acc['correct']:>5}/{acc['clips']:<4}"
        f"{100 * acc['accuracy']:>7.1f}%{age['p50']:>9.2f}{age['p95']:>9.2f}{age['p99']:>9.2f}"
        f"{run['skipped_frame_pct']:>9.2f}%{run['dropped_by_mediapipe_pct']:>9.2f}%"
    )


def spread(runs: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for name in dict.fromkeys(r["variant"] for r in runs):
        p95 = [r["stages_ms"]["frame_age"]["p95"] for r in runs if r["variant"] == name]
        out[name] = {"p95_min": min(p95), "p95_max": max(p95), "p95_spread": max(p95) - min(p95)}
    return out


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Replay labeled clips at their real frame rate and report clip accuracy "
        "and software pipeline latency."
    )
    parser.add_argument("--clips", type=Path, default=CLIP_DIR)
    parser.add_argument("--config", type=Path)
    parser.add_argument(
        "--resolution", nargs="*", default=[], help="resize frames, for example 640x360"
    )
    parser.add_argument(
        "--mode", nargs="*", choices=RUNNING_MODES, default=[], help="tracker running modes"
    )
    parser.add_argument("--delegate", nargs="*", choices=DELEGATES, default=[])
    parser.add_argument("--model", nargs="*", default=[], help="hand landmarker .task files")
    parser.add_argument("--repeat", type=int, default=2, help="runs of the whole set")
    parser.add_argument("--note", default="", help="conditions: light, power plan, other apps")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.repeat <= 0:
        print("--repeat must be greater than 0", file=sys.stderr)
        return 2

    try:
        cfg = load_config(args.config)
        clips = load_labels(args.clips)
        sizes = [parse_size(text) for text in args.resolution] or [None]
        configs = variants(cfg, args.mode, args.delegate, args.model)
        for each in configs:
            validate(each)
    except GestureMouseError as exc:
        print(exc, file=sys.stderr)
        return 2

    runs: list[dict[str, Any]] = []
    failed: list[dict[str, str]] = []
    print(f"{len(clips)} clips: {dict(Counter(c.label for c in clips))}")
    print(
        f"{'variant':<34}{'run':>4}{'correct':>10}{'acc':>8}"
        f"{'p50':>9}{'p95':>9}{'p99':>9}{'skipped':>10}{'dropped':>10}"
    )
    try:
        for each in configs:
            for size in sizes:
                name = variant_name(each, size)
                for repeat in range(1, args.repeat + 1):
                    try:
                        measured = run_set(each, clips, make_tracker, size)
                    except ConfigError as exc:
                        failed.append({"variant": name, "error": " ".join(exc.problems)})
                        print(f"{name:<34} failed: {failed[-1]['error']}")
                        break
                    run = {
                        "variant": name,
                        "repeat": repeat,
                        "model_bytes": model_bytes(each.tracker.model_path),
                        **measured,
                    }
                    runs.append(run)
                    print(describe(run))
    except GestureMouseError as exc:
        print(exc, file=sys.stderr)
        return 3

    result = {
        "date": datetime.now().isoformat(timespec="seconds"),
        "note": args.note,
        "measure": "software pipeline latency: frame arrival to mouse action, in ms",
        "machine": machine_record(),
        "clip_count": len(clips),
        "labels": dict(Counter(c.label for c in clips)),
        "spread": spread(runs),
        "failed": failed,
        "runs": runs,
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = args.output or OUT_DIR / f"replay-{datetime.now():%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"Saved {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
