"""Query PR and CI state for one exact commit SHA via gh. Read-only."""

import argparse
import json
import re
import subprocess
import sys

REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
SHA_RE = re.compile(r"^[0-9a-fA-F]{40}$")
FAIL_CONCLUSIONS = {"failure", "timed_out", "cancelled", "action_required",
                    "stale", "startup_failure"}
PASS_CONCLUSIONS = {"success", "neutral", "skipped"}
PR_VIEW_FIELDS = ("state,mergeable,mergeStateStatus,headRefOid,mergedAt,"
                  "isDraft,title,url,baseRefName,headRefName")


class GhError(Exception):
    pass


def gh(*args):
    """Run gh and return stdout text. Raise GhError on any failure."""
    try:
        proc = subprocess.run(["gh", *args], capture_output=True, text=True,
                              timeout=60)
    except FileNotFoundError:
        raise GhError("gh not found")
    except subprocess.TimeoutExpired:
        raise GhError("gh timed out")
    if proc.returncode != 0:
        msg = (proc.stderr or proc.stdout).strip().splitlines()
        raise GhError(msg[0] if msg else f"gh exit {proc.returncode}")
    return proc.stdout


def gh_json(*args, runner=None):
    try:
        return json.loads((runner or gh)(*args))
    except json.JSONDecodeError:
        raise GhError("gh returned invalid JSON")


def pr_state(raw_state, merged):
    if merged:
        return "merged"
    return "closed" if str(raw_state).lower() == "closed" else "open"


def build_pr(item, repo, sha, runner):
    head_sha = ((item.get("head") or {}).get("sha")) or ""
    matches = head_sha.lower() == sha.lower()
    pr = {
        "number": item.get("number"),
        "title": item.get("title"),
        "state": pr_state(item.get("state"), item.get("merged_at")),
        "draft": bool(item.get("draft")),
        "url": item.get("html_url"),
        "base_ref": (item.get("base") or {}).get("ref"),
        "head_ref": (item.get("head") or {}).get("ref"),
        "head_sha": head_sha,
        "matches_head": matches,
        "mergeable": None,
        "merge_state_status": None,
        "merge_info_applies_to_sha": matches,
    }
    try:
        view = gh_json("pr", "view", str(item.get("number")), "--repo", repo,
                       "--json", PR_VIEW_FIELDS, runner=runner)
        view_head = view.get("headRefOid") or ""
        if view_head:
            pr["head_sha"] = view_head
            matches = view_head.lower() == sha.lower()
            pr["matches_head"] = matches
            pr["merge_info_applies_to_sha"] = matches
            pr["mergeable"] = view.get("mergeable")
            pr["merge_state_status"] = view.get("mergeStateStatus")
        else:  # cannot verify which head the merge info describes
            pr["merge_info_applies_to_sha"] = False
        if view.get("mergedAt"):
            pr["state"] = "merged"
    except GhError:
        # degrade: keep base info, merge fields stay null, not applicable
        pr["merge_info_applies_to_sha"] = False
    return pr


def pr_summary(prs):
    if not prs:
        return "none"
    if len(prs) > 1:
        return "multiple"
    return "matched" if prs[0]["matches_head"] else "stale_head"


def summarize_ci(sha, check_runs, statuses):
    checks = []
    failed = pending = passed = 0
    for run in check_runs:
        status, concl = run.get("status"), run.get("conclusion")
        if status != "completed":
            pending += 1
        elif concl in FAIL_CONCLUSIONS:
            failed += 1
        elif concl in PASS_CONCLUSIONS:
            passed += 1
        else:  # completed with unknown conclusion: not a pass
            pending += 1
        checks.append({"source": "check_run", "name": run.get("name"),
                       "status": status, "conclusion": concl,
                       "url": run.get("html_url")})
    for st in statuses:
        state = st.get("state")
        if state in ("failure", "error"):
            failed += 1
        elif state == "success":
            passed += 1
        else:
            pending += 1
        checks.append({"source": "commit_status", "name": st.get("context"),
                       "status": "completed" if state != "pending" else "pending",
                       "conclusion": state, "url": st.get("target_url")})
    total = len(checks)
    if total == 0:
        state = "none"
    elif failed:
        state = "fail"
    elif pending:
        state = "pending"
    else:
        state = "pass"
    return {"sha": sha, "state": state, "total": total, "passed": passed,
            "failed": failed, "pending": pending, "checks": checks}


def empty_ci(sha, state):
    return {"sha": sha, "state": state, "total": 0, "passed": 0, "failed": 0,
            "pending": 0, "checks": []}


MAX_PAGES = 20
PER_PAGE = 100


def paged(path, runner, key, what, total_from=None):
    """Fetch all pages of path. total_from: use total_count of the response."""
    items, page = [], 1
    while page <= MAX_PAGES:
        data = gh_json("api", f"{path}?per_page={PER_PAGE}&page={page}",
                       runner=runner)
        if total_from is None:  # plain list endpoint
            chunk = data
            if not isinstance(chunk, list):
                raise GhError(f"unexpected {what} response")
            items.extend(chunk)
            if len(chunk) < PER_PAGE:
                return items
        else:
            chunk = data.get(key) or []
            total = data.get("total_count", len(chunk))
            items.extend(chunk)
            if len(items) >= total:
                return items
            if not chunk:
                break
        page += 1
    raise GhError(f"incomplete {what} pagination")


def query(repo, sha, runner=None):
    sha = sha.lower()
    base = f"repos/{repo}/commits/{sha}"
    try:
        items, seen = [], set()
        for i in paged(f"{base}/pulls", runner, None, "pulls"):
            if i.get("number") not in seen:
                seen.add(i.get("number"))
                items.append(i)
        runs = paged(f"{base}/check-runs", runner, "check_runs",
                     "check-runs", total_from=True)
        statuses = paged(f"{base}/status", runner, "statuses",
                         "commit statuses", total_from=True)
        prs = [build_pr(i, repo, sha, runner) for i in items]
        ci = summarize_ci(sha, runs, statuses)
    except GhError as exc:
        return {"version": 1, "repo": repo, "sha": sha,
                "availability": "unavailable", "error": str(exc),
                "pr_summary": "none", "prs": [], "ci": empty_ci(sha, "unavailable")}
    return {"version": 1, "repo": repo, "sha": sha, "availability": "ok",
            "error": None, "pr_summary": pr_summary(prs), "prs": prs, "ci": ci}


def render_text(res):
    lines = [f"{res['repo']} @ {res['sha']}"]
    if res["availability"] != "ok":
        lines.append(f"查询不可用: {res['error']}")
        return "\n".join(lines)
    if not res["prs"]:
        lines.append("PR: 无")
    for pr in res["prs"]:
        draft = " draft" if pr["draft"] else ""
        lines.append(f"PR #{pr['number']} [{pr['state']}{draft}] {pr['title']} "
                     f"({pr['base_ref']} <- {pr['head_ref']})")
        if not pr["matches_head"]:
            lines.append(f"  提示: 提交属于 PR 历史但非当前 head（head={pr['head_sha']}），合并状态不适用于此提交")
        else:
            lines.append(f"  mergeable={pr['mergeable'] or '-'} "
                         f"merge_state={pr['merge_state_status'] or '-'}")
        lines.append(f"  {pr['url']}")
    ci = res["ci"]
    lines.append(f"CI: {ci['state']} (共 {ci['total']}, 通过 {ci['passed']}, "
                 f"失败 {ci['failed']}, 进行中 {ci['pending']})")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, help="owner/repo")
    parser.add_argument("--sha", required=True, help="full 40-char commit SHA")
    parser.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args(argv)
    if not REPO_RE.match(args.repo):
        print(f"pr_ci: invalid --repo {args.repo!r}, expected owner/repo",
              file=sys.stderr)
        return 2
    if not SHA_RE.match(args.sha):
        print("pr_ci: --sha must be a full 40-char hex commit SHA",
              file=sys.stderr)
        return 2
    res = query(args.repo, args.sha)
    if args.as_json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(render_text(res))
    if res["availability"] != "ok":
        print(f"pr_ci: unavailable: {res['error']}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
