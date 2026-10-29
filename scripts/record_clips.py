from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from gesture_mouse.camera import Camera
from gesture_mouse.config import load_config
from gesture_mouse.errors import GestureMouseError
from gesture_mouse.overlay import RED, WHITE, draw_text
from gesture_mouse.replay import CLIP_LABELS, append_label

OUT_DIR = Path(__file__).resolve().parent.parent / "output" / "clips"
WINDOW = "Record clips"
COUNTDOWN_S = 3.0


def save_clip(path: Path, frames: list[np.ndarray], fps: float) -> None:
    height, width = frames[0].shape[:2]
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), fps, (width, height))
    if not writer.isOpened():
        raise OSError(f"cannot write {path}")
    try:
        for frame in frames:
            writer.write(frame)
    finally:
        writer.release()


def show(frame: np.ndarray, lines: list[tuple[str, tuple[int, int, int]]]) -> int:
    preview = cv2.flip(frame, 1)
    for i, (text, color) in enumerate(lines):
        draw_text(preview, text, (10, 30 + 30 * i), color)
    cv2.imshow(WINDOW, preview)
    return int(cv2.waitKey(1)) & 0xFF


def record_one(
    cam: Camera, label: str, seconds: float, index: int, count: int
) -> tuple[list[np.ndarray], float]:
    title = f"{label} {index}/{count}"
    end = time.perf_counter() + COUNTDOWN_S
    while (left := end - time.perf_counter()) > 0:
        frame, _ = cam.read()
        if show(frame, [(title, WHITE), (f"get ready: {left:.1f} s", WHITE)]) in (ord("q"), 27):
            raise KeyboardInterrupt
    frames: list[np.ndarray] = []
    start = time.perf_counter()
    end = start + seconds
    while (left := end - time.perf_counter()) > 0:
        frame, _ = cam.read()
        frames.append(frame.copy())
        if show(frame, [(title, WHITE), (f"REC {left:.1f} s", RED)]) in (ord("q"), 27):
            raise KeyboardInterrupt
    return frames, time.perf_counter() - start


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Record short labeled webcam clips for the replay benchmark. "
        "Clips stay on this computer in output/clips, which Git ignores."
    )
    parser.add_argument("label", choices=CLIP_LABELS)
    parser.add_argument("--count", type=int, default=5, help="clips to record")
    parser.add_argument("--seconds", type=float, default=4.0, help="length of each clip")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--camera", type=int)
    parser.add_argument("--out", type=Path, default=OUT_DIR)
    args = parser.parse_args()
    if args.count <= 0 or args.seconds <= 0:
        print("--count and --seconds must be greater than 0", file=sys.stderr)
        return 2

    overrides = {"camera": {"index": args.camera}} if args.camera is not None else {}
    try:
        cfg = load_config(args.config, overrides)
    except GestureMouseError as exc:
        print(exc, file=sys.stderr)
        return 2

    args.out.mkdir(parents=True, exist_ok=True)
    cam = Camera(cfg.camera)
    saved = 0
    try:
        cam.open()
        for i in range(1, args.count + 1):
            frames, duration = record_one(cam, args.label, args.seconds, i, args.count)
            fps = len(frames) / duration
            name = f"{args.label}-{datetime.now():%Y%m%d-%H%M%S}-{i}.avi"
            save_clip(args.out / name, frames, fps)
            append_label(args.out, name, args.label)
            saved += 1
            print(f"Saved {name}: {len(frames)} frames at {fps:.1f} fps")
    except KeyboardInterrupt:
        print("Stopped")
    except (GestureMouseError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 3
    finally:
        cam.release()
        cv2.destroyAllWindows()
    print(f"{saved} clips saved in {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
