"""Check Linux machine load before starting a bee. Exit 0 permits dispatch."""

import os
import sys
from pathlib import Path


def read_io_pressure():
    try:
        lines = Path("/proc/pressure/io").read_text().splitlines()
    except FileNotFoundError:
        return None
    for line in lines:
        kind, *metrics = line.split()
        if kind == "full":
            values = dict(field.split("=", 1) for field in metrics)
            return float(values["avg10"])
    raise ValueError("missing full IO pressure reading")


def main():
    cores = len(os.sched_getaffinity(0))
    load = os.getloadavg()[0]
    pressure = read_io_pressure()
    io_ok = pressure is None or 0 <= pressure < 30
    allow = load <= cores and io_ok
    reading = "unavailable" if pressure is None else f"{pressure:g}%"
    print(f"load {load:.2f}/{cores} cores, IO full avg10 {reading}, "
          f"{'dispatch' if allow else 'wait'}")
    return 0 if allow else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (AttributeError, OSError, KeyError, ValueError) as error:
        sys.exit(f"Cannot check dispatch load: {error}")
