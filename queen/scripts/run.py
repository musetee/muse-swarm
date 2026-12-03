"""Launch one swarm client command and record lifecycle events as JSON lines."""

import argparse
import fcntl
import json
import os
import re
import signal
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import route  # noqa: E402
import verdict  # noqa: E402
from status import proc_starttime, read_events  # noqa: E402

POLL_SECONDS = 0.15
TERM_GRACE_SECONDS = 3.0
EXIT_TIMEOUT = 124
EXIT_NO_START = 125
EXIT_SPAWN_FAILED = 127

SECRET_FLAGS = {
    "--token", "--api-key", "--apikey", "--password", "--secret",
    "--access-token", "--auth-token", "--bearer",
}
HEADER_FLAGS = {"-H", "--header"}
SECRET_WORD = re.compile(
    r"token|secret|password|api[-_]?key|authorization|credential",
    re.IGNORECASE)


def utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def events_path():
    override = os.environ.get("MUSE_SWARM_EVENTS")
    if override:
        return Path(override)
    base = os.environ.get("XDG_STATE_HOME")
    root = Path(base) if base else Path.home() / ".local" / "state"
    return root / "muse-swarm" / "events.jsonl"


def write_record(fd, record):
    view = memoryview((json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8"))
    while len(view):
        view = view[os.write(fd, view):]


def append_event(record):
    path = events_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        write_record(fd, record)
    finally:
        os.close(fd)


def append_start(record):
    """Append a start event with dispatch_seq = 1 + the highest seq of its task_key.

    Read and append share one exclusive lock, so the seq is strictly increasing
    per task_key even for concurrent dispatches. Old events without a seq count as 0.
    """
    path = events_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        seqs = [e.get("dispatch_seq") for e in read_events(path) or []
                if e.get("type") == "start" and e.get("task_key") == record["task_key"]]
        top = max((n for n in seqs if isinstance(n, int) and not isinstance(n, bool)),
                  default=0)
        record = {**record, "dispatch_seq": top + 1}
        write_record(fd, record)
    finally:
        os.close(fd)  # also releases the lock
    return record


def redact_cmd(argv):
    redacted = []
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg.lower() in SECRET_FLAGS or arg in HEADER_FLAGS:
            redacted.append(arg)
            if index + 1 < len(argv):
                following = argv[index + 1]
                hide = arg.lower() in SECRET_FLAGS or SECRET_WORD.search(following)
                redacted.append("<redacted>" if hide else following)
                index += 2
            else:
                index += 1
            continue
        if "=" in arg:
            key, _, value = arg.partition("=")
            if SECRET_WORD.search(key) or (
                    key in HEADER_FLAGS and SECRET_WORD.search(value)):
                redacted.append(f"{key}=<redacted>")
            else:
                redacted.append(arg)
            index += 1
            continue
        redacted.append(arg)
        index += 1
    return redacted


def terminate_group(proc):
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        pass
    try:
        proc.wait(timeout=TERM_GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        proc.wait()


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


def cleanup_group(pgid):
    """Kill leftover group members after the leader already exited."""
    if not group_alive(pgid):
        return
    try:
        os.killpg(pgid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        return
    deadline = time.monotonic() + TERM_GRACE_SECONDS
    while group_alive(pgid) and time.monotonic() < deadline:
        time.sleep(POLL_SECONDS)
    try:
        os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def main():
    argv = sys.argv[1:]
    if "--" in argv:
        sep = argv.index("--")
        command, argv = argv[sep + 1:], argv[:sep]
    else:
        command = []
    parser = argparse.ArgumentParser(
        description="Launch one already-chosen client command, log its output "
                    "and append lifecycle events to the swarm events file.")
    parser.add_argument("--role", required=True,
                        choices=("queen", "worker", "guard", "scout"),
                        help="swarm role recorded on the start event")
    parser.add_argument("--client", default=None,
                        help="vendor/client name (e.g. devin, claude, "
                             "codex); default: basename of command[0]")
    parser.add_argument("--model", required=True,
                        help="requested model recorded on the start event")
    parser.add_argument("--repo", required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--log", required=True,
                        help="file receiving the child's stdout and stderr")
    parser.add_argument("--timeout", type=float, required=True,
                        help="seconds before the child is stopped (exit 124)")
    parser.add_argument("--first-output", type=float, default=300,
                        help="seconds to wait for the first log bytes "
                             "(default: 300)")
    parser.add_argument("--beat-interval", type=float, default=30,
                        help="seconds between log-size checks (default: 30)")
    parser.add_argument("--id", default=None,
                        help="job id (default: random)")
    parser.add_argument("--task-key", default=None,
                        help="dispatch key; re-dispatches of one key get an "
                             "increasing dispatch_seq (default: role:repo:sha7)")
    args = parser.parse_args(argv)
    if not command:
        parser.error("missing command after --")

    job_id = args.id or uuid.uuid4().hex[:12]
    log_path = Path(args.log)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    client = args.client or Path(command[0]).name
    start_event = {
        "type": "start", "id": job_id, "role": args.role,
        "client": client, "model": args.model,
        "family": route.resolve_family(client, args.model),
        "repo": args.repo, "sha": args.sha, "log": str(log_path),
        "task_key": args.task_key or f"{args.role}:{args.repo}:{args.sha.strip().lower()[:7]}",
        "cmd": redact_cmd(command),
    }
    stop_signum = []

    def on_stop_signal(signum, _frame):
        stop_signum.append(signum)

    signal.signal(signal.SIGTERM, on_stop_signal)
    signal.signal(signal.SIGINT, on_stop_signal)

    try:
        proc = subprocess.Popen(command, stdin=subprocess.DEVNULL,
                                stdout=log_fd, stderr=log_fd,
                                start_new_session=True)
    except OSError as error:
        append_start({**start_event, "pid": None, "pgid": None,
                      "pid_starttime": None, "at": utc_now()})
        append_event({"type": "end", "id": job_id, "exit": EXIT_SPAWN_FAILED,
                      "status": "failed", "at": utc_now()})
        os.close(log_fd)
        print(f"run: cannot start {command[0]}: {error}", file=sys.stderr)
        return EXIT_SPAWN_FAILED

    append_start({**start_event, "pid": proc.pid, "pgid": proc.pid,
                  "pid_starttime": proc_starttime(proc.pid),
                  "at": utc_now()})
    start_size = os.fstat(log_fd).st_size
    last_size = start_size
    first_deadline = time.monotonic() + args.first_output
    deadline = time.monotonic() + args.timeout
    next_beat = time.monotonic() + args.beat_interval
    exit_code = status = None

    while True:
        now = time.monotonic()
        code = proc.poll()
        size = os.fstat(log_fd).st_size
        if stop_signum:
            signum = stop_signum[0]
            print(f"run: job {job_id} caught signal {signum}, stopping",
                  file=sys.stderr)
            terminate_group(proc)
            exit_code, status = 128 + signum, "stopped"
            break
        if code is not None:
            exit_code = code if code >= 0 else 128 + -code
            status = "ok" if code == 0 else "failed"
            cleanup_group(proc.pid)
            break
        if size <= start_size and now >= first_deadline:
            print(f"run: job {job_id} produced no output within "
                  f"{args.first_output:g}s, stopping", file=sys.stderr)
            terminate_group(proc)
            exit_code, status = EXIT_NO_START, "no-start"
            break
        if now >= deadline:
            print(f"run: job {job_id} exceeded timeout {args.timeout:g}s, "
                  f"stopping", file=sys.stderr)
            terminate_group(proc)
            exit_code, status = EXIT_TIMEOUT, "timeout"
            break
        if now >= next_beat:
            next_beat = now + args.beat_interval
            if size != last_size:
                last_size = size
                append_event({"type": "beat", "id": job_id, "bytes": size,
                              "at": utc_now()})
        time.sleep(POLL_SECONDS)

    end = {"type": "end", "id": job_id, "exit": exit_code,
           "status": status, "at": utc_now()}
    if args.role == "guard" and status == "ok":
        parsed = verdict.parse_guard_log(log_path, args.sha)
        end.update(verdict=parsed["verdict"], sha_verified=parsed["sha_verified"])
    append_event(end)
    os.close(log_fd)
    print(f"run: job {job_id} ended: {status} (exit {exit_code})",
          file=sys.stderr)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
