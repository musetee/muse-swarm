"""Read the swarm events file and report job states. Read-only."""

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

ACTIVE_STATES = {"running", "stalled"}
ENDED_STATES = {"ok", "failed", "timeout", "no-start", "stopped"}
DAY_SECONDS = 24 * 3600

ROLE_LABELS = {
    "queen": "蜂后",
    "worker": "工蜂",
    "guard": "守卫蜂",
    "scout": "侦察蜂",
}


def default_events_path():
    override = os.environ.get("MUSE_SWARM_EVENTS")
    if override:
        return Path(override)
    base = os.environ.get("XDG_STATE_HOME")
    root = Path(base) if base else Path.home() / ".local" / "state"
    return root / "muse-swarm" / "events.jsonl"


def parse_at(text):
    if not isinstance(text, str):
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _stat_fields(pid):
    """Fields of /proc/<pid>/stat after the command name (state is [0])."""
    try:
        return Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()
    except OSError:
        return []


def _starttime(fields):
    try:
        return int(fields[19])
    except (IndexError, ValueError):
        return None


def proc_starttime(pid):
    """Linux /proc start ticks (stat field 22), used to detect PID reuse."""
    return _starttime(_stat_fields(pid))


def pid_alive(pid, recorded_starttime=None):
    """True if pid runs and, when a start time was recorded, is still that process."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    except OSError:
        return False
    fields = _stat_fields(pid)
    if fields and fields[0] == "Z":
        return False
    if recorded_starttime is not None:  # a reused PID is a different process
        return _starttime(fields) == recorded_starttime
    return True


def read_events(path):
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except OSError as error:
        print(f"status: cannot read {path}: {error}", file=sys.stderr)
        return None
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


def build_jobs(events, now, stall):
    grouped = {}
    for event in events:
        job_id = event.get("id")
        if job_id is None:
            continue
        slot = grouped.setdefault(job_id, {"start": None, "beats": [], "end": None})
        kind = event.get("type")
        if kind == "start" and slot["start"] is None:
            slot["start"] = event
        elif kind == "beat":
            slot["beats"].append(event)
        # "stopped" is terminal: a zombie end arriving later cannot revive the job.
        elif kind == "end" and (slot["end"] is None
                                or slot["end"].get("status") != "stopped"):
            slot["end"] = event

    jobs = []
    for job_id, slot in grouped.items():
        start = slot["start"] or {}
        end = slot["end"]
        started = start.get("at")
        last_output = started
        for beat in slot["beats"]:
            if beat.get("at"):
                last_output = beat["at"]
        last_ts = parse_at(last_output) or now

        if end is not None:
            state = str(end.get("status") or "failed")
            end_ts = parse_at(end.get("at")) or now
            idle = max(0, int(end_ts - last_ts))
        elif not pid_alive(start.get("pid"), start.get("pid_starttime")):
            state = "gone"
            idle = max(0, int(now - last_ts))
        elif now - last_ts > stall:
            state = "stalled"
            idle = int(now - last_ts)
        else:
            state = "running"
            idle = max(0, int(now - last_ts))

        role = start.get("role")
        jobs.append({
            "id": job_id,
            "role": role,
            "role_label": ROLE_LABELS.get(role, role),
            "client": start.get("client"),
            "model": start.get("model"),
            "family": start.get("family"),
            "repo": start.get("repo"),
            "sha": start.get("sha"),
            "task_key": start.get("task_key"),
            "dispatch_seq": start.get("dispatch_seq"),
            "started": started,
            "last_output": last_output,
            "idle_seconds": idle,
            "state": state,
            "pid": start.get("pid"),
            "exit": end.get("exit") if end else None,
            "verdict": end.get("verdict") if end else None,
            "_log": start.get("log"),
            "_end_at": end.get("at") if end else None,
        })
    jobs.sort(key=lambda job: job.get("started") or "")
    return jobs


def keep_recent(job, now):
    if job["state"] in ACTIVE_STATES:
        return True
    if job["state"] == "gone":
        started = parse_at(job["started"])
        return started is not None and now - started <= DAY_SECONDS
    end_ts = parse_at(job["_end_at"])
    return end_ts is not None and now - end_ts <= DAY_SECONDS


def print_table(jobs):
    columns = ["id", "role", "client", "model", "repo", "sha", "state",
               "idle_seconds", "started", "last_output"]
    rows = []
    for job in jobs:
        shown = {**job, "role": job.get("role_label")}
        rows.append(["-" if shown.get(col) is None else str(shown[col])
                     for col in columns])
    widths = [max([len(col)] + [len(row[i]) for row in rows])
              for i, col in enumerate(columns)]
    print("  ".join(col.ljust(widths[i]) for i, col in enumerate(columns)))
    for row in rows:
        print("  ".join(row[i].ljust(widths[i]) for i in range(len(columns))))


def main():
    parser = argparse.ArgumentParser(
        description="Report swarm job states from the events file (read-only).")
    parser.add_argument("--json", action="store_true",
                        help="emit {\"version\": 1, \"jobs\": [...]}")
    parser.add_argument("--all", action="store_true",
                        help="list every job, not just active and recent ones")
    parser.add_argument("--stall", type=float, default=900,
                        help="seconds without output before a live job is "
                             "stalled (default: 900)")
    parser.add_argument("--events", default=None,
                        help="events file path (default: MUSE_SWARM_EVENTS or "
                             "XDG state dir)")
    args = parser.parse_args()

    path = Path(args.events) if args.events else default_events_path()
    events = read_events(path)
    if events is None:
        return 2
    now = time.time()
    jobs = build_jobs(events, now, args.stall)
    if not args.all:
        jobs = [job for job in jobs if keep_recent(job, now)]
    for job in jobs:
        job.pop("_end_at", None)
        job.pop("_log", None)
    if args.json:
        print(json.dumps({"version": 1, "jobs": jobs}, ensure_ascii=False))
    else:
        print_table(jobs)
    return 0


if __name__ == "__main__":
    sys.exit(main())
