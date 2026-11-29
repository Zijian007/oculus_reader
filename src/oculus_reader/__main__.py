"""Inspect Quest device-coordinate poses and buttons over ADB."""

from __future__ import annotations

import argparse
import json
import time
from collections import deque

from .reader import OculusReader


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ip", help="Quest address for Wi-Fi ADB. Omit for USB.")
    parser.add_argument("--port", type=int, default=5555, help="ADB TCP port.")
    parser.add_argument("--fps", action="store_true", help="Print incoming sample frequency.")
    args = parser.parse_args(argv)

    samples = deque(maxlen=1)

    def on_sample(transforms, buttons, received_at):
        samples.append((received_at, transforms, buttons))

    try:
        reader = OculusReader(
            ip_address=args.ip, port=args.port, print_FPS=args.fps, run=False, on_sample=on_sample,
        )
        try:
            reader.run()
            print("Waiting for Quest logcat samples", flush=True)
            while reader.running:
                if samples:
                    received_at, transforms, buttons = samples[-1]
                    report = {
                        "recv_age_ms": round((time.monotonic() - received_at) * 1000),
                        "device_transforms": {side: matrix.tolist() for side, matrix in transforms.items()},
                        "buttons": buttons,
                    }
                    print(json.dumps(report), flush=True)
                time.sleep(0.25)
        finally:
            reader.stop()
    except KeyboardInterrupt:
        return 0
    except (RuntimeError, OSError) as exc:
        parser.exit(1, f"Quest ADB: {exc}\n")
    parser.exit(1, "Quest ADB: logcat stream closed\n")


if __name__ == "__main__":
    raise SystemExit(main())
