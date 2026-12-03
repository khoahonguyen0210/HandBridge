from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import onnxruntime
import pandas as pd
from common import DEFAULT_DATA, GESTURES, MODEL_DIR, read_emg, recordings, save_json
from generic_neuromotor_interface.cler import (
    DEBOUNCE,
    THRESHOLD,
    TOLERANCE,
    compute_cler,
    compute_confusion_matrix,
    detect_gesture_events,
    map_gestures_to_probabilities,
)

from handbridge.emg_decoder import EventDecoder, sigmoid
from handbridge.emg_source import StreamingModel

RELEASES = ("index_release", "middle_release")
DECODE_ROWS = 100


def model_logits(path: Path, emg: np.ndarray, chunk: int) -> np.ndarray:
    session = onnxruntime.InferenceSession(str(path), providers=["CPUExecutionProvider"])
    model = StreamingModel(session)
    return np.concatenate([model.push(emg[i : i + chunk])[0] for i in range(0, len(emg), chunk)])


def decode(logits: np.ndarray, times_s: np.ndarray) -> pd.DataFrame:
    decoder = EventDecoder(GESTURES, THRESHOLD, DEBOUNCE * 1000, RELEASES)
    events = []
    for i in range(0, len(logits), DECODE_ROWS):
        rows, times = logits[i : i + DECODE_ROWS], times_s[i : i + DECODE_ROWS] * 1000
        events += decoder.update(rows, list(times))
    return pd.DataFrame(
        {
            "name": [e.name for e in events],
            "time": [e.t_ms / 1000 for e in events],
            "start": [e.t_ms / 1000 for e in events],
            "end": [e.t_ms / 1000 for e in events],
        }
    )


def delays_ms(events: pd.DataFrame, prompts: pd.DataFrame) -> list[float]:
    out = []
    for name, group in prompts.groupby("name"):
        times = np.sort(events.loc[events["name"] == name, "time"].to_numpy())
        for t in group["time"].to_numpy():
            lo, hi = np.searchsorted(times, [t + TOLERANCE[0], t + TOLERANCE[1]], side="left")
            if lo < hi:
                out.append(float((times[lo] - t) * 1000))
    return out


def score(path: Path, model: Path, chunk: int) -> dict[str, Any]:
    emg, times = read_emg(path)
    prompts = pd.read_hdf(path, "prompts")
    logits = model_logits(model, emg, chunk)
    prob_times = times[20::10][: len(logits)]
    ours = decode(logits, prob_times)
    probs = sigmoid(logits.astype(np.float64)).T
    meta = detect_gesture_events(
        map_gestures_to_probabilities(probs, prob_times), THRESHOLD, DEBOUNCE
    )
    same = len(meta) == len(ours) and (
        (meta["name"].to_numpy() == ours["name"].to_numpy()).all()
        and np.allclose(meta["time"].to_numpy(), ours["time"].to_numpy(), atol=1e-6)
    )
    confusion = compute_confusion_matrix(ours, prompts, TOLERANCE)
    return {
        "recording": path.name,
        "minutes": round(float(times[-1] - times[0]) / 60, 1),
        "events": len(ours),
        "same_events_as_meta": bool(same),
        "cler": round(float(compute_cler(probs, prob_times, prompts)), 4),
        "confusion": confusion,
        "detected": Counter(ours["name"]),
        "prompts": Counter(prompts["name"]),
        "delays_ms": delays_ms(ours, prompts),
    }


def per_gesture(runs: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    confusion: Counter[tuple[str, str | None]] = sum((r["confusion"] for r in runs), Counter())
    detected: Counter[str] = sum((r["detected"] for r in runs), Counter())
    prompts: Counter[str] = sum((r["prompts"] for r in runs), Counter())
    table = {}
    for g in GESTURES:
        correct = confusion[(g, g)]
        precision = round(correct / detected[g], 4) if detected[g] else None
        table[g] = {
            "prompts": prompts[g],
            "detected": detected[g],
            "correct": correct,
            "precision": None if g in RELEASES else precision,
            "recall": round(correct / prompts[g], 4) if prompts[g] else None,
        }
    return table


def main() -> int:
    parser = argparse.ArgumentParser(description="Score decoded EMG events against prompts.")
    parser.add_argument("--model", type=Path, default=MODEL_DIR / "discrete_gestures.onnx")
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--chunk", type=int, default=2000, help="samples per model call")
    args = parser.parse_args()

    runs = []
    for path in recordings(args.data):
        run = score(path, args.model, args.chunk)
        runs.append(run)
        print(
            f"{path.name}: {run['minutes']} min, {run['events']} events, CLER {run['cler']}, "
            f"same events as Meta's offline code: {run['same_events_as_meta']}"
        )
    table = per_gesture(runs)
    delays = sorted(d for r in runs for d in r["delays_ms"])
    actions = {g: v for g, v in table.items() if g not in RELEASES}
    correct = sum(v["correct"] for v in actions.values())
    detected = sum(v["detected"] for v in actions.values())
    prompted = sum(v["prompts"] for v in actions.values())
    print(
        f"\n{'gesture':<16}{'prompts':>8}{'detected':>9}{'correct':>8}{'precision':>10}{'recall':>8}"
    )
    for g, v in table.items():
        precision = "-" if v["precision"] is None else f"{v['precision']:.3f}"
        print(
            f"{g:<16}{v['prompts']:>8}{v['detected']:>9}{v['correct']:>8}"
            f"{precision:>10}{v['recall']:>8.3f}"
        )
    overall = {
        "precision": round(correct / detected, 4),
        "recall": round(correct / prompted, 4),
        "delay_ms_p50": round(float(np.percentile(delays, 50)), 1),
        "delay_ms_p95": round(float(np.percentile(delays, 95)), 1),
    }
    print(
        f"7 actions       {prompted:>8}{detected:>9}{correct:>8}"
        f"{overall['precision']:>10.3f}{overall['recall']:>8.3f}"
    )
    print(
        f"delay from prompt to event: p50 {overall['delay_ms_p50']} ms, "
        f"p95 {overall['delay_ms_p95']} ms"
    )
    out = save_json(
        f"score-{args.model.stem}.json",
        {
            "date": datetime.now().isoformat(timespec="seconds"),
            "model": args.model.name,
            "rules": {"threshold": THRESHOLD, "debounce_s": DEBOUNCE, "tolerance_s": TOLERANCE},
            "precision": "correct events / events the decoder found; not given for releases, "
            "because a release with no button held does nothing and Meta's scorer drops it",
            "overall": "the 7 gestures that are not releases",
            "recall": "correct events / prompts, per gesture; matching by Meta's cler.py",
            "result": overall,
            "per_gesture": table,
            "recordings": [
                {k: r[k] for k in ("recording", "minutes", "events", "same_events_as_meta", "cler")}
                for r in runs
            ],
        },
    )
    print(f"Saved {out}")
    return 0 if all(r["same_events_as_meta"] for r in runs) else 1


if __name__ == "__main__":
    raise SystemExit(main())
