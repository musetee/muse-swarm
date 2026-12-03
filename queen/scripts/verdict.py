"""Parse guard verdicts and check the merge gate. Stdlib only."""

import argparse
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import route  # noqa: E402
import status  # noqa: E402

VERDICT_RE = re.compile(r"\bVERDICT\s*:\s*\W*(PASS|ISSUES|BLOCKED|FAIL)\b", re.I)


def parse_guard_log(log_path, expected_sha):
    bad = {"verdict": "invalid-evidence", "sha_verified": False}
    try:
        text = Path(log_path).read_text(encoding="utf-8", errors="replace")
    except (OSError, TypeError):
        return {**bad, "reason": "missing log"}
    found = [m.group(1).upper() for m in VERDICT_RE.finditer(text)]
    sha = (expected_sha or "").strip().lower()
    verified = len(sha) >= 7 and any(
        sha.startswith(t) or t.startswith(sha)
        for t in re.findall(r"[0-9a-f]{7,40}", text.lower()))
    if not found:
        return {**bad, "sha_verified": verified, "reason": "missing verdict"}
    if not verified:
        return {**bad, "reason": "missing sha"}
    verdict = "ISSUES" if found[-1] == "FAIL" else found[-1]
    return {"verdict": verdict, "sha_verified": True, "reason": None}


def job_family(job, pool_cfg=None):
    """Family stamped at dispatch, else resolved from client and model."""
    stamped = str(job.get("family") or "").strip().lower()
    return stamped or route.resolve_family(job["client"], job["model"], pool_cfg)


def dispatch_order(job):
    """Newest dispatch wins: highest (dispatch_seq, start time); legacy seq is 0."""
    seq = job.get("dispatch_seq")
    seq = seq if isinstance(seq, int) and not isinstance(seq, bool) else 0
    return (seq, status.parse_at(job.get("started")) or 0.0)


def sha_match(a, b):
    a, b = (a or "").lower(), (b or "").lower()
    return len(a) >= 7 and len(b) >= 7 and (a.startswith(b) or b.startswith(a))


def job_verdict(job):
    if job.get("verdict"):
        return job["verdict"]
    if job.get("_log"):  # legacy end event without a verdict
        return parse_guard_log(job["_log"], job.get("sha"))["verdict"]
    return "invalid-evidence"


def last_seen(job):
    return status.parse_at(job.get("_end_at") or job.get("last_output")
                           or job.get("started")) or 0.0


def round_workers(jobs, repo, sha, task_key=None):
    """Workers whose code the guard on `sha` is answering for.

    With a task key: exactly the workers dispatched under it. Without one: every
    worker on the repo, minus those last seen before the latest guard PASS on a
    different SHA (that earlier round was already cross-reviewed); a worker on
    the target SHA always counts.
    """
    workers = [j for j in jobs if j["role"] == "worker" and j["repo"] == repo]
    if task_key is not None:
        return [j for j in workers if j.get("task_key") == task_key]
    passes = [last_seen(j) for j in jobs
              if j["role"] == "guard" and j["repo"] == repo and j["state"] == "ok"
              and not sha_match(j["sha"], sha) and job_verdict(j) == "PASS"]
    boundary = max(passes, default=None)
    return [j for j in workers if boundary is None or sha_match(j["sha"], sha)
            or last_seen(j) > boundary]


def check_merge_gate(events, repo, sha, now=None, stall=900,
                     allow_same_vendor=False, task_key=None, pool_cfg=None):
    jobs = status.build_jobs(events, now if now is not None else time.time(), stall)
    reasons, warnings = [], []
    active = [j["id"] for j in jobs if j["state"] in status.ACTIVE_STATES]
    if active:
        reasons.append("active jobs still running/stalled")
    guards = [j for j in jobs if j["role"] == "guard" and j["repo"] == repo
              and j["state"] == "ok" and sha_match(j["sha"], sha)]
    # Newest dispatch wins; on a full tie the later entry wins, as before.
    guard = max(enumerate(guards), key=lambda p: (*dispatch_order(p[1]), p[0]),
                default=(None, None))[1]
    verdict = job_verdict(guard) if guard else None
    if verdict != "PASS":
        reasons.append(f"no exact-SHA guard PASS (latest: {verdict or 'none'})")
    if pool_cfg is None:
        try:
            pool_cfg = route.load_pool_config()
        except route.PoolConfigError:
            pool_cfg = route.builtin_pool_config()
    # Every worker of this round counts, not just the last one.
    workers = round_workers(jobs, repo, sha, task_key)
    if task_key is not None and not workers:
        reasons.append(f"no workers found for task_key {task_key!r}")
    worker_families = sorted({job_family(j, pool_cfg) for j in workers})
    guard_family = job_family(guard, pool_cfg) if guard else None
    same = guard_family is not None and guard_family in worker_families
    if same and allow_same_vendor:
        warnings.append("same-vendor guard review allowed by flag")
    elif same:
        reasons.append("same-vendor guard review")
    return {"ok": not reasons, "repo": repo, "sha": sha,
            "guard_id": guard["id"] if guard else None, "verdict": verdict,
            "same_vendor": same, "guard_family": guard_family,
            "worker_families": worker_families, "active_jobs": active,
            "reasons": reasons, "warnings": warnings}


def main():
    ap = argparse.ArgumentParser(description="Merge gate check (read-only).")
    ap.add_argument("--repo", required=True)
    ap.add_argument("--sha", required=True)
    ap.add_argument("--events", default=None)
    ap.add_argument("--stall", type=float, default=900)
    ap.add_argument("--allow-same-vendor", action="store_true")
    ap.add_argument("--task-key", default=None,
                    help="only count workers dispatched with this task key")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    path = Path(args.events) if args.events else status.default_events_path()
    events = status.read_events(path)
    if events is None:
        return 2
    res = check_merge_gate(events, args.repo, args.sha, stall=args.stall,
                           allow_same_vendor=args.allow_same_vendor,
                           task_key=args.task_key)
    if args.json:
        print(json.dumps(res, ensure_ascii=False))
    else:
        print(("MERGE-OK" if res["ok"] else "MERGE-BLOCKED") + " " + args.repo
              + "@" + args.sha[:7]
              + "".join("; " + r for r in res["reasons"] + res["warnings"]))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
