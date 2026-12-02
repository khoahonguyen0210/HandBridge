from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

from gesture_mouse.app import GestureMouseApp, OpenCvDisplay, make_camera, mirror_frame
from gesture_mouse.camera_source import CameraSource
from gesture_mouse.config import load_config
from gesture_mouse.errors import GestureMouseError
from gesture_mouse.hand_tracker import create_tracker
from gesture_mouse.metrics import (
    CpuMeter,
    FrameGapCounter,
    Recorder,
    machine_record,
    rounded,
    stage_table,
)
from gesture_mouse.mouse_controller import DryRunBackend, MouseController
from gesture_mouse.replay import CountingTracker, NoDisplay, parse_size

OUT_DIR = Path(__file__).resolve().parent.parent / "output" / "benchmarks"


def main() -> int:
    parser = argparse.ArgumentParser(description="Time each stage of the real pipeline.")
    parser.add_argument("--frames", type=int, default=2000)
    parser.add_argument("--warmup", type=int, default=100)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--no-show", action="store_true", help="do not open the preview window")
    parser.add_argument("--note", default="", help="conditions: hand or no hand, light, power")
    parser.add_argument("--resolution", help="ask the camera for this size, for example 1280x720")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    try:
        overrides = {}
        if args.resolution:
            width, height = parse_size(args.resolution)
            overrides["camera"] = {"width": width, "height": height}
        cfg = load_config(args.config, overrides)
        tracker = CountingTracker(create_tracker(cfg.tracker))
    except GestureMouseError as exc:
        print(exc, file=sys.stderr)
        return 2

    camera = make_camera(cfg.camera)
    display = None
    mouse = MouseController(DryRunBackend(), cfg.cursor)
    try:
        camera.open()
        tracker.start()
        display = NoDisplay() if args.no_show else OpenCvDisplay("Benchmark (dry run)")
        source = CameraSource(camera, tracker, cfg.gesture, mirror_frame)
        app = GestureMouseApp(cfg, source, mouse, display, dry_run=True)
        for _ in range(args.warmup):
            app.step()
        app.metrics = Recorder()
        app.gaps = FrameGapCounter(camera.reported.get("fps") or cfg.camera.fps)
        failed_before = camera.failed_reads
        replaced_before = getattr(camera, "replaced", 0)
        tracker.hand_frames = 0
        cpu = CpuMeter()
        start = time.perf_counter()
        for _ in range(args.frames):
            app.step()
            if not app.running:
                break
        elapsed = time.perf_counter() - start
        cpu_use = cpu.read()
        frames = len(app.metrics.samples["total"])
        failed = camera.failed_reads - failed_before
        replaced = getattr(camera, "replaced", 0) - replaced_before
        hand_frames = tracker.hand_frames
    except GestureMouseError as exc:
        print(exc, file=sys.stderr)
        return 3
    finally:
        mouse.release_all()
        tracker.close()
        camera.release()
        if display is not None:
            display.close()

    stages = rounded(app.metrics.summary())
    result = {
        "date": datetime.now().isoformat(timespec="seconds"),
        "note": args.note,
        "measure": "software pipeline time per frame, in ms (not end-to-end latency)",
        "machine": machine_record(),
        "camera": {
            "backend": cfg.camera.backend,
            "reported": camera.reported,
            "latest_frame_only": cfg.camera.latest_frame_only,
        },
        "running_mode": cfg.tracker.running_mode,
        "tracker": tracker.stats(),
        "frames": frames,
        "warmup": args.warmup,
        "frames_with_hand": hand_frames,
        "elapsed_s": round(elapsed, 3),
        "achieved_fps": round(frames / elapsed, 2) if elapsed > 0 else 0.0,
        "failed_reads": failed,
        "failed_read_pct": round(100 * failed / (frames + failed), 3) if frames else 0.0,
        "missed_frames": app.gaps.missed,
        "replaced_frames": replaced,
        "missed_frame_pct": round(app.gaps.missed_pct(), 3),
        "cpu": {k: round(v, 1) for k, v in cpu_use.items()},
        "stages_ms": stages,
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = args.output or OUT_DIR / f"run-{datetime.now():%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps(result, indent=2), encoding="utf-8")

    print(f"{frames} frames in {elapsed:.1f} s = {result['achieved_fps']} FPS")
    print(f"frames with a hand: {hand_frames}; failed reads: {failed}")
    print(f"missed camera frames: {app.gaps.missed} ({result['missed_frame_pct']}%)")
    print(f"CPU: {result['cpu']['one_core_pct']}% of one core")
    print(stage_table(stages))
    print(f"Saved {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
