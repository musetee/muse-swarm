"""Offline end-to-end tests for pr_ci.py using a fake gh on PATH."""

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
REPO = "o/r"
SHA = "a" * 40
NEW = "b" * 40

FAKE_GH = """#!%s
import json, os, sys
d = os.environ["FAKE_GH_DIR"]
a = sys.argv[1:]
if os.path.exists(d + "/fail"):
    sys.stderr.write("gh: not logged in\\n"); sys.exit(1)
if a[0] == "api":
    key = a[1].rsplit("/", 1)[1].split("?")[0]
    if "page=" in a[1] and not a[1].endswith("page=1"):
        key += ".p" + a[1].rsplit("page=", 1)[1]
else:
    key = "view" + a[2]
try:
    sys.stdout.write(open(d + "/" + key + ".json").read())
except FileNotFoundError:
    sys.stderr.write("not found\\n"); sys.exit(1)
""" % sys.executable


def pr_item(number, head, state="open", merged_at=None, draft=False):
    return {"number": number, "title": f"t{number}", "state": state,
            "draft": draft, "html_url": f"http://x/{number}",
            "merged_at": merged_at, "base": {"ref": "main"},
            "head": {"ref": "feat", "sha": head}}


def run_item(name, status="completed", conclusion="success"):
    return {"name": name, "status": status, "conclusion": conclusion,
            "html_url": "http://c/" + name}


class PrCiTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        gh = self.dir / "bin" / "gh"
        gh.parent.mkdir()
        gh.write_text(FAKE_GH)
        gh.chmod(gh.stat().st_mode | stat.S_IXUSR)
        self.env = dict(os.environ, FAKE_GH_DIR=str(self.dir),
                        PATH=f"{gh.parent}{os.pathsep}{os.environ['PATH']}")
        self.setup_gh([], [], [])

    def put(self, name, data):
        (self.dir / f"{name}.json").write_text(json.dumps(data))

    def setup_gh(self, prs, runs, statuses, views=None):
        self.put("pulls", prs)
        self.put("check-runs", {"total_count": len(runs), "check_runs": runs})
        self.put("status", {"statuses": statuses})
        for pr in prs:
            n = pr["number"]
            view = (views or {}).get(n, {
                "mergeable": "MERGEABLE", "mergeStateStatus": "CLEAN",
                "mergedAt": pr.get("merged_at"),
                "headRefOid": pr["head"]["sha"]})
            self.put(f"view{n}", view)

    def pr_ci(self, *args, sha=SHA, repo=REPO, json_out=True):
        cmd = [sys.executable, str(SCRIPTS / "pr_ci.py"), "--repo", repo,
               "--sha", sha, *args]
        if json_out:
            cmd.append("--json")
        return subprocess.run(cmd, capture_output=True, text=True,
                              env=self.env, timeout=60)

    def result(self):
        proc = self.pr_ci()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_no_pr(self):
        res = self.result()
        self.assertEqual(res["version"], 1)
        self.assertEqual(res["pr_summary"], "none")
        self.assertEqual(res["prs"], [])
        self.assertEqual(res["availability"], "ok")

    def test_matched_states(self):
        cases = [("open", None, "open"), ("closed", None, "closed"),
                 ("closed", "2026-01-01T00:00:00Z", "merged")]
        for raw, merged_at, want in cases:
            with self.subTest(want=want):
                self.setup_gh([pr_item(1, SHA, raw, merged_at)], [], [])
                res = self.result()
                pr = res["prs"][0]
                self.assertEqual(res["pr_summary"], "matched")
                self.assertEqual(pr["state"], want)
                self.assertTrue(pr["matches_head"])
                self.assertTrue(pr["merge_info_applies_to_sha"])
                self.assertEqual(pr["mergeable"], "MERGEABLE")
                self.assertEqual(pr["merge_state_status"], "CLEAN")
                self.assertEqual(pr["head_sha"], SHA)

    def test_stale_head_uses_old_sha_ci(self):
        # query SHA's CI is red; the PR's new head would be green
        self.setup_gh([pr_item(2, NEW)], [run_item("old", conclusion="failure")], [])
        res = self.result()
        pr = res["prs"][0]
        self.assertEqual(res["pr_summary"], "stale_head")
        self.assertFalse(pr["matches_head"])
        self.assertFalse(pr["merge_info_applies_to_sha"])
        self.assertEqual(pr["head_sha"], NEW)
        self.assertEqual(res["ci"]["sha"], SHA)
        self.assertEqual(res["ci"]["state"], "fail")

    def test_ci_requests_only_input_sha(self):
        self.setup_gh([pr_item(2, NEW)], [], [])
        log = self.dir / "calls.log"
        gh = self.dir / "bin" / "gh"
        gh.write_text(gh.read_text().replace(
            "a = sys.argv[1:]\n",
            "a = sys.argv[1:]\nopen(d + '/calls.log', 'a').write(' '.join(a) + '\\n')\n"))
        self.result()
        for line in log.read_text().splitlines():
            if "check-runs" in line or line.endswith("/status?per_page=100"):
                self.assertIn(SHA, line)
                self.assertNotIn(NEW, line)

    def test_multiple_prs(self):
        self.setup_gh([pr_item(1, SHA), pr_item(2, NEW, "closed")], [], [])
        res = self.result()
        self.assertEqual(res["pr_summary"], "multiple")
        self.assertEqual([p["number"] for p in res["prs"]], [1, 2])

    def test_no_ci_is_none_not_pass(self):
        res = self.result()
        self.assertEqual(res["ci"]["state"], "none")
        self.assertEqual(res["ci"]["total"], 0)

    def test_ci_pending_fail_pass(self):
        cases = {
            "pending": ([run_item("a"), run_item("b", "in_progress", None)], []),
            "pending_status": ([run_item("a")], [{"context": "s", "state": "pending"}]),
            "fail": ([run_item("a"), run_item("b", conclusion="timed_out")], []),
            "fail_status": ([run_item("a")], [{"context": "s", "state": "error"}]),
            "pass": ([run_item("a"), run_item("b", conclusion="skipped"),
                      run_item("c", conclusion="neutral")],
                     [{"context": "s", "state": "success"}]),
        }
        for name, (runs, sts) in cases.items():
            with self.subTest(name=name):
                self.setup_gh([], runs, sts)
                ci = self.result()["ci"]
                self.assertEqual(ci["state"], name.split("_")[0])
                self.assertEqual(ci["total"], len(runs) + len(sts))
                self.assertEqual(ci["sha"], SHA)
        self.assertEqual(ci["passed"], 4)
        self.assertEqual({c["source"] for c in ci["checks"]},
                         {"check_run", "commit_status"})

    def test_pr_view_failure_degrades(self):
        self.setup_gh([pr_item(1, SHA)], [], [])
        (self.dir / "view1.json").unlink()
        res = self.result()
        self.assertEqual(res["availability"], "ok")
        self.assertIsNone(res["prs"][0]["mergeable"])

    def test_unavailable_and_status_independent(self):
        (self.dir / "fail").write_text("")
        proc = self.pr_ci()
        self.assertEqual(proc.returncode, 3)
        res = json.loads(proc.stdout)
        self.assertEqual(res["availability"], "unavailable")
        self.assertEqual(res["ci"]["state"], "unavailable")
        self.assertIn("not logged in", res["error"])
        self.assertTrue(proc.stderr.strip())
        env = dict(self.env, MUSE_SWARM_EVENTS=str(self.dir / "none.jsonl"))
        st = subprocess.run([sys.executable, str(SCRIPTS / "status.py"), "--json"],
                            capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(st.returncode, 0, st.stderr)

    def test_gh_missing(self):
        env = dict(self.env, PATH="/nonexistent")
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS / "pr_ci.py"), "--repo", REPO,
             "--sha", SHA, "--json"], capture_output=True, text=True, env=env)
        self.assertEqual(proc.returncode, 3)
        self.assertEqual(json.loads(proc.stdout)["availability"], "unavailable")

    def test_invalid_args(self):
        for kw in ({"sha": SHA[:7]}, {"sha": "g" * 40}, {"repo": "noslash"},
                   {"repo": "a/b/c"}):
            with self.subTest(kw=kw):
                proc = self.pr_ci(**kw)
                self.assertEqual(proc.returncode, 2)
                self.assertTrue(proc.stderr.strip())
                self.assertEqual(proc.stdout, "")

    def test_text_output(self):
        self.setup_gh([pr_item(2, NEW)], [], [])
        proc = self.pr_ci(json_out=False)
        self.assertEqual(proc.returncode, 0)
        self.assertIn("非当前 head", proc.stdout)
        self.assertIn("CI: none", proc.stdout)

    def test_race_head_changed_in_view(self):
        self.setup_gh([pr_item(3, SHA)], [], [], views={3: {
            "mergeable": "MERGEABLE", "mergeStateStatus": "CLEAN",
            "headRefOid": NEW}})
        res = self.result()
        pr = res["prs"][0]
        self.assertFalse(pr["matches_head"])
        self.assertFalse(pr["merge_info_applies_to_sha"])
        self.assertEqual(pr["head_sha"], NEW)
        self.assertEqual(res["pr_summary"], "stale_head")

    def test_view_without_head_not_trusted(self):
        self.setup_gh([pr_item(3, SHA)], [], [], views={3: {
            "mergeable": "MERGEABLE", "mergeStateStatus": "CLEAN"}})
        pr = self.result()["prs"][0]
        self.assertFalse(pr["merge_info_applies_to_sha"])
        self.assertIsNone(pr["mergeable"])

    def test_status_truncated_is_unavailable(self):
        self.put("status", {"total_count": 101, "state": "failure",
                            "statuses": [{"state": "success", "context": f"c{i}"}
                                         for i in range(100)]})
        self.put("status.p2", {"total_count": 101, "statuses": []})
        proc = self.pr_ci()
        self.assertEqual(proc.returncode, 3)
        res = json.loads(proc.stdout)
        self.assertEqual(res["availability"], "unavailable")
        self.assertEqual(res["ci"]["state"], "unavailable")

    def test_pagination_collects_all_pages(self):
        self.put("status", {"total_count": 101, "statuses": [
            {"state": "success", "context": f"c{i}"} for i in range(100)]})
        self.put("status.p2", {"total_count": 101, "statuses": [
            {"state": "failure", "context": "last"}]})
        first = [pr_item(n, SHA) for n in range(1, 101)]
        self.put("pulls", first)
        self.put("pulls.p2", [pr_item(101, SHA)])
        for n in range(1, 102):
            self.put(f"view{n}", {"mergeable": "MERGEABLE",
                     "mergeStateStatus": "CLEAN", "headRefOid": SHA})
        res = self.result()
        self.assertEqual(res["ci"]["total"], 101)
        self.assertEqual(res["ci"]["failed"], 1)
        self.assertEqual(res["ci"]["state"], "fail")
        self.assertEqual(len(res["prs"]), 101)
        self.assertEqual(res["prs"][-1]["number"], 101)

    def test_uppercase_sha_normalized(self):
        res = json.loads(self.pr_ci(sha=SHA.upper()).stdout)
        self.assertEqual(res["sha"], SHA)


if __name__ == "__main__":
    unittest.main()
