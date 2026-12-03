"""Verify the dispatch gate exists and is callable, then wait for load."""

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

GATE_TIMEOUT_SECONDS = 120


def gate_problem(gate):
    if not gate.exists():
        return f"gate does not exist: {gate}"
    if not gate.is_file():
        return f"gate is not a regular file: {gate}"
    if gate.suffix == ".py":
        if not os.access(gate, os.R_OK):
            return f"gate is not readable: {gate}"
    elif not os.access(gate, os.X_OK):
        return f"gate is not executable: {gate}"
    return None


def gate_command(gate):
    if gate.suffix == ".py":
        return [sys.executable, str(gate)]
    return [str(gate)]


def main():
    parser = argparse.ArgumentParser(
        description="Check the dispatch gate is callable, then wait until it "
                    "permits dispatch. Never dispatches work itself.")
    parser.add_argument(
        "--gate",
        default=str(Path(__file__).resolve().with_name("gate.py")),
        help="path to the gate script (default: gate.py next to this script)")
    parser.add_argument("--deadline", type=float, default=600,
                        help="stop waiting after this many seconds (default: 600)")
    parser.add_argument("--interval", type=float, default=5,
                        help="seconds between gate checks (default: 5)")
    args = parser.parse_args()

    gate = Path(args.gate)
    problem = gate_problem(gate)
    if problem:
        print(f"wait_gate: {problem}", file=sys.stderr)
        return 2

    command = gate_command(gate)
    deadline = time.monotonic() + args.deadline
    while True:
        try:
            probe = subprocess.run(command, capture_output=True, text=True,
                                   timeout=GATE_TIMEOUT_SECONDS)
        except (OSError, subprocess.TimeoutExpired) as error:
            print(f"wait_gate: cannot run gate {gate}: {error}", file=sys.stderr)
            return 2
        output = (probe.stdout + probe.stderr).strip()
        if probe.returncode == 0:
            print(f"wait_gate: {output}", file=sys.stderr)
            return 0
        if probe.returncode != 1 or "wait" not in output:
            print(f"wait_gate: gate failed (exit {probe.returncode}): {output}",
                  file=sys.stderr)
            return 2
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            print(f"wait_gate: gate still refused dispatch after "
                  f"{args.deadline:g}s: {output}", file=sys.stderr)
            return 124
        wait = min(args.interval, remaining)
        print(f"wait_gate: {output}; retrying in {wait:g}s", file=sys.stderr)
        time.sleep(wait)


if __name__ == "__main__":
    sys.exit(main())
