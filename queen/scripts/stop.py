"""Stop one swarm task: terminate its process group and mark it stopped."""

import argparse
import json
import os
import signal
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from status import pid_alive, proc_starttime  # noqa: E402

POLL_SECONDS = 0.1


def utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def default_events_path():
    override = os.environ.get("MUSE_SWARM_EVENTS")
    if override:
        return Path(override)
    base = os.environ.get("XDG_STATE_HOME")
    root = Path(base) if base else Path.home() / ".local" / "state"
    return root / "muse-swarm" / "events.jsonl"


def append_event(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        view = memoryview(data)
        while len(view):
            view = view[os.write(fd, view):]
    finally:
        os.close(fd)


def read_events(path):
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    events = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return events


def group_alive(pgid):
    if not isinstance(pgid, int) or isinstance(pgid, bool) or pgid <= 0:
        return False
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def wrapper_pid(pid):
    """PID of the run.py wrapper that spawned pid, if still alive."""
    try:
        tail = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2]
        ppid = int(tail.split()[1])
    except (OSError, IndexError, ValueError):
        return None
    if ppid <= 1:
        return None
    try:
        cmdline = Path(f"/proc/{ppid}/cmdline").read_bytes()
    except OSError:
        return None
    return ppid if b"run.py" in cmdline else None


def same_group(pid, pgid):
    try:
        return os.getpgid(pid) == pgid
    except OSError:
        return False


def verified_owner(start, pid, pgid):
    """True if pid is still the same process the start event recorded."""
    recorded = start.get("pid_starttime")
    if recorded is not None:
        return proc_starttime(pid) == recorded
    return same_group(pid, pgid)


def main():
    parser = argparse.ArgumentParser(
        description="Stop one swarm task: SIGTERM its process group, "
                    "escalate to SIGKILL after --grace, then record a "
                    "stopped end event.")
    parser.add_argument("task_id", help="id recorded on the start event")
    parser.add_argument("--events", default=None,
                        help="events file path (default: MUSE_SWARM_EVENTS or "
                             "XDG state dir)")
    parser.add_argument("--grace", type=float, default=3.0,
                        help="seconds to wait after SIGTERM before SIGKILL "
                             "(default: 3.0)")
    args = parser.parse_args()

    path = Path(args.events) if args.events else default_events_path()
    start = end = None
    found = False
    for event in read_events(path):
        if event.get("id") != args.task_id:
            continue
        found = True
        kind = event.get("type")
        if kind == "start" and start is None:
            start = event
        elif kind == "end":
            end = event

    if not found:
        print(f"stop: no task {args.task_id} in {path}", file=sys.stderr)
        return 1
    if end is not None:
        print(f"stop: task {args.task_id} already ended "
              f"({end.get('status')})", file=sys.stderr)
        return 0

    start = start or {}
    pid = start.get("pid")
    pgid = start.get("pgid") or pid
    pid_ok = pid_alive(pid)
    grp_ok = group_alive(pgid)

    if not pid_ok and not grp_ok:
        append_event(path, {"type": "end", "id": args.task_id, "exit": None,
                            "status": "stopped", "at": utc_now()})
        print(f"stop: task {args.task_id} already gone, marked stopped")
        return 0

    if pid_ok and not verified_owner(start, pid, pgid):
        print(f"stop: pid {pid} is not the recorded process (PID reused?); "
              f"refusing to signal anything", file=sys.stderr)
        return 2

    wrap = wrapper_pid(pid) if pid_ok else None
    if wrap is not None:
        try:
            os.kill(wrap, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass
    if grp_ok:
        try:
            os.killpg(pgid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass
    elif pid_ok:
        try:
            os.kill(pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass

    deadline = time.monotonic() + args.grace
    while time.monotonic() < deadline:
        if not group_alive(pgid) and not pid_alive(pid):
            break
        time.sleep(POLL_SECONDS)
    if group_alive(pgid):
        try:
            os.killpg(pgid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    if pid_alive(pid):
        try:
            os.kill(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    if group_alive(pgid) or pid_alive(pid):
        print(f"stop: task {args.task_id} still has live processes after "
              f"SIGKILL", file=sys.stderr)

    append_event(path, {"type": "end", "id": args.task_id, "exit": 143,
                        "status": "stopped", "at": utc_now()})
    print(f"stop: task {args.task_id} stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
