from __future__ import annotations

import struct
from pathlib import Path

from gesture_mouse.serial_backend import MsgType, encode

CORPUS = Path(__file__).resolve().parent / "corpus"


def seeds() -> dict[str, bytes]:
    frames = {
        "hello": encode(MsgType.HELLO, 0, b"\x01"),
        "hello_ack": encode(MsgType.HELLO_ACK, 1, b"\x01\x01\x00"),
        "move": encode(MsgType.MOVE, 2, struct.pack("<hh", 120, -45)),
        "button_down": encode(MsgType.BUTTON, 3, b"\x00\x01"),
        "button_up": encode(MsgType.BUTTON, 4, b"\x00\x00"),
        "scroll": encode(MsgType.SCROLL, 5, struct.pack("<b", -3)),
        "state": encode(MsgType.STATE, 6, b"\x02"),
        "heartbeat": encode(MsgType.HEARTBEAT, 7),
        "release_all": encode(MsgType.RELEASE_ALL, 8),
        "ack": encode(MsgType.ACK, 9, b"\x08"),
        "nack": encode(MsgType.NACK, 10, b"\x08\x01"),
        "seq_wrap": encode(MsgType.HEARTBEAT, 255),
    }
    frames["back_to_back"] = frames["move"] + frames["button_down"] + frames["heartbeat"]
    frames["garbage_first"] = b"\x00\xa5\xff\x13" + frames["state"]
    return frames


def main() -> int:
    CORPUS.mkdir(exist_ok=True)
    for name, data in seeds().items():
        (CORPUS / f"{name}.bin").write_bytes(data)
    print(f"Wrote {len(seeds())} seed files to {CORPUS}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
