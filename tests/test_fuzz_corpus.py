from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

from gesture_mouse.serial_backend import decode

SCRIPT = Path(__file__).resolve().parent.parent / "firmware" / "fuzz" / "seed_corpus.py"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("seed_corpus", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["seed_corpus"] = module
    spec.loader.exec_module(module)
    return module


def test_committed_seeds_match_the_protocol() -> None:
    sc = load_script()
    files = {p.stem: p.read_bytes() for p in sc.CORPUS.glob("*.bin")}
    assert files == sc.seeds()


def test_every_seed_holds_valid_frames() -> None:
    for name, data in load_script().seeds().items():
        frames = decode(data)
        assert frames, name
        assert len(frames) == (3 if name == "back_to_back" else 1)
