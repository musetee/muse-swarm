"""Tests for verdict.py and the run.py guard-verdict seam."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import route  # noqa: E402

REPO = "musetee/muse-swarm"
NOW = datetime.now(timezone.utc)
AT = NOW.strftime("%Y-%m-%dT%H:%M:%SZ")
EARLIER = (NOW - timedelta(seconds=30)).strftime("%Y-%m-%dT%H:%M:%SZ")


class VerdictTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name)
        self.events = self.work / "events.jsonl"
        # Hermetic: the built-in pool, never the user's model-pool.json.
        self.env = dict(os.environ, MUSE_SWARM_EVENTS=str(self.events),
                        XDG_CONFIG_HOME=str(self.work / "xdg"))
        self.env.pop(route.POOL_CONFIG_ENV, None)

    def script(self, name, *args):
        return subprocess.run([sys.executable, str(SCRIPTS / name), *map(str, args)],
                              capture_output=True, text=True, env=self.env,
                              timeout=60)

    def gate(self, sha, *extra):
        return self.script("verdict.py", "--repo", REPO, "--sha", sha, *extra)

    def add(self, *records):
        with self.events.open("a") as fh:
            for rec in records:
                fh.write(json.dumps(rec) + "\n")

    def job(self, jid, role, client, model, sha, state="ok", verdict=None, pid=None,
            at=AT, **extra):
        self.add({"type": "start", "id": jid, "role": role, "client": client,
                  "model": model, "repo": REPO, "sha": sha, "pid": pid, "at": at,
                  **extra})
        if state == "ok":
            self.end(jid, verdict, at)

    def end(self, jid, verdict=None, at=AT):
        end = {"type": "end", "id": jid, "exit": 0, "status": "ok", "at": at}
        if verdict:
            end["verdict"] = verdict
        self.add(end)

    def gate_json(self, sha="aaa1111", *extra):
        proc = self.gate(sha, "--json", *extra)
        return proc.returncode, json.loads(proc.stdout)

    def guard_run(self, text, sha="aaa1111", jid="g1"):
        code = f"print({text!r})"
        proc = self.script("run.py", "--role", "guard", "--client", "devin",
                           "--model", "swe-2-high", "--repo", REPO, "--sha", sha,
                           "--log", self.work / f"{jid}.log", "--id", jid,
                           "--timeout", 30,
                           "--", sys.executable, "-c", code)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return [e for e in map(json.loads, self.events.read_text().splitlines())
                if e["type"] == "end" and e["id"] == jid][0]

    def worker(self, client="agy", model="claude-opus"):
        self.job("w1", "worker", client, model, "aaa1111")

    def test_1_issues_verdict_blocks(self):
        self.worker()
        end = self.guard_run("reviewed aaa1111\n**VERDICT: ISSUES**")
        self.assertEqual(end["verdict"], "ISSUES")
        self.assertEqual(self.gate("aaa1111").returncode, 1)

    def test_2_missing_sha_or_verdict_is_invalid(self):
        self.worker()
        end = self.guard_run("VERDICT: PASS", jid="g1")
        self.assertEqual(end["verdict"], "invalid-evidence")
        self.assertFalse(end["sha_verified"])
        self.assertEqual(self.gate("aaa1111").returncode, 1)
        end = self.guard_run("checked aaa1111 only", jid="g2")
        self.assertEqual(end["verdict"], "invalid-evidence")
        self.assertEqual(self.gate("aaa1111").returncode, 1)

    def test_3_stale_sha_blocks(self):
        self.worker()
        end = self.guard_run("sha aaa1111\nVERDICT: PASS")
        self.assertEqual(end["verdict"], "PASS")
        self.assertEqual(self.gate("aaa1111").returncode, 0)
        self.assertEqual(self.gate("bbb2222").returncode, 1)

    def test_4_same_vendor(self):
        self.job("w1", "worker", "claude", "claude-opus", "aaa1111")
        self.job("g1", "guard", "claude", "claude-sonnet", "aaa1111", verdict="PASS")
        self.assertEqual(self.gate("aaa1111").returncode, 1)
        proc = self.gate("aaa1111", "--allow-same-vendor")
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("same-vendor", proc.stdout)

    def test_5_active_job_blocks(self):
        self.job("w1", "worker", "agy", "claude-opus", "aaa1111")
        self.job("g1", "guard", "devin", "swe-2-high", "aaa1111", verdict="PASS")
        self.job("w2", "worker", "agy", "claude-opus", "aaa1111",
                 state="running", pid=os.getpid())
        proc = self.gate("aaa1111", "--json")
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(json.loads(proc.stdout)["active_jobs"], ["w2"])

    def test_6_happy_path_and_legacy_log(self):
        self.job("w1", "worker", "agy", "claude-opus", "aaa1111")
        self.guard_run("sha aaa1111\nVERDICT: PASS")
        proc = self.gate("aaa1111", "--json")
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertTrue(json.loads(proc.stdout)["ok"])

    # --- #21 regression: family is one rule, every worker counts ----------

    def test_7_any_contributing_worker_family_blocks_guard(self):
        # Claude wrote the commit, OpenAI added one line last, a Claude guard approves.
        self.job("w1", "worker", "claude", "fable", "aaa1111")
        self.job("w2", "worker", "codex", "gpt-6.2-astra", "aaa1111")
        self.job("g1", "guard", "claude", "claude-sonnet", "aaa1111", verdict="PASS")
        code, res = self.gate_json()
        self.assertEqual(code, 1)
        self.assertFalse(res["ok"])
        self.assertTrue(res["same_vendor"])
        self.assertEqual(res["worker_families"], ["claude", "openai"])
        self.assertEqual(res["guard_family"], "claude")

    def test_8_fable_on_claude_clients_is_claude(self):
        cfg = route.builtin_pool_config()
        for client in ("claude", "agy_claude"):
            self.assertEqual(route.resolve_family(client, "fable", cfg), "claude")
        self.job("w1", "worker", "agy_claude", "fable", "aaa1111")
        self.job("g1", "guard", "claude", "claude-opus-5-5-high", "aaa1111", verdict="PASS")
        code, res = self.gate_json()
        self.assertEqual(code, 1)
        self.assertTrue(res["same_vendor"])

    def test_9_devin_running_gemini_is_gemini(self):
        cfg = route.builtin_pool_config()
        self.assertEqual(
            route.resolve_family("devin", "fusion-gemini-4-neon-xhigh", cfg), "gemini")
        self.job("w1", "worker", "devin", "fusion-gemini-4-neon-xhigh", "aaa1111")
        self.job("g1", "guard", "agy", "gemini-4-neon-high", "aaa1111", verdict="PASS")
        code, res = self.gate_json()
        self.assertEqual(code, 1)
        self.assertTrue(res["same_vendor"])
        self.assertEqual(res["guard_family"], "gemini")

    def test_10_resolve_family_table(self):
        cfg = route.builtin_pool_config()
        for client, model, family in (
                ("codex", "gpt-6.2-astra", "openai"), ("x", "astra", "openai"),
                ("agy", "gemini-4-neon-high", "gemini"),
                ("agy", "claude-opus-5-5-high", "claude"),
                ("claude", "claude-sonnet", "claude"), ("gemini", "", "gemini"),
                ("codex", "", "openai"), ("devin", "swe-2-high", "devin"),
                ("devin", "default", "devin")):
            self.assertEqual(route.resolve_family(client, model, cfg), family,
                             (client, model))

    def test_11_stamped_family_wins_and_task_key_scopes(self):
        self.job("w1", "worker", "agy", "mystery", "aaa1111", family="claude",
                 task_key="pr-1")
        self.job("w2", "worker", "codex", "gpt-6.2-astra", "aaa1111", task_key="pr-2")
        self.job("g1", "guard", "claude", "fable", "aaa1111", verdict="PASS")
        self.assertTrue(self.gate_json()[1]["same_vendor"])
        code, res = self.gate_json("aaa1111", "--task-key", "pr-2")
        self.assertEqual((code, res["worker_families"]), (0, ["openai"]))

    def test_12_run_stamps_family_and_monotonic_dispatch_seq(self):
        self.guard_run("sha aaa1111\nVERDICT: PASS", jid="g1")
        self.guard_run("sha aaa1111\nVERDICT: PASS", jid="g2")
        starts = [e for e in map(json.loads, self.events.read_text().splitlines())
                  if e["type"] == "start"]
        self.assertEqual([e["family"] for e in starts], ["devin", "devin"])
        self.assertEqual({e["task_key"] for e in starts}, {f"guard:{REPO}:aaa1111"})
        self.assertEqual([e["dispatch_seq"] for e in starts], [1, 2])

    # --- #21 regression: newest dispatch decides, not the latest line -----

    def test_13_stale_guard_finishing_late_cannot_overwrite(self):
        self.job("w1", "worker", "codex", "gpt-6.2-astra", "aaa1111")
        # seq 2 re-dispatch (clock stepped back) says ISSUES; stale seq 1 PASSes last.
        self.job("g1", "guard", "agy", "gemini-4-neon-high", "aaa1111", state="running",
                 dispatch_seq=1)
        self.job("g2", "guard", "agy", "gemini-4-neon-high", "aaa1111", state="running",
                 dispatch_seq=2, at=EARLIER)
        self.end("g2", "ISSUES")
        self.end("g1", "PASS")
        code, res = self.gate_json()
        self.assertEqual(code, 1)
        self.assertEqual((res["guard_id"], res["verdict"]), ("g2", "ISSUES"))
        self.assertIn("MERGE-BLOCKED", self.gate("aaa1111").stdout)

    def test_14_zombie_end_after_stopped_guard_is_ignored(self):
        self.job("w1", "worker", "codex", "gpt-6.2-astra", "aaa1111")
        self.job("g1", "guard", "agy", "gemini-4-neon-high", "aaa1111", state="running")
        self.add({"type": "end", "id": "g1", "exit": 143, "status": "stopped", "at": AT})
        self.end("g1", "PASS")
        code, res = self.gate_json()
        self.assertEqual((code, res["guard_id"]), (1, None))

    # --- #21 R1 regression: round scoping, typo key, ties ---------------

    def test_15_earlier_pr_workers_do_not_poison_next_pr(self):
        self.job("w1", "worker", "claude", "fable", "1111111", at=EARLIER)
        self.job("g1", "guard", "agy", "gemini-4-neon-high", "1111111", verdict="PASS",
                 at=EARLIER)
        self.job("w2", "worker", "codex", "gpt-6.2-astra", "2222222")
        self.job("g2", "guard", "claude", "fable", "2222222", verdict="PASS")
        code, res = self.gate_json("2222222")
        self.assertEqual((code, res["worker_families"]), (0, ["openai"]))
        self.assertTrue(res["ok"])

    def test_16_task_key_matching_no_worker_fails_closed(self):
        self.job("w1", "worker", "codex", "gpt-6.2-astra", "aaa1111", task_key="pr-1")
        self.job("g1", "guard", "claude", "fable", "aaa1111", verdict="PASS")
        code, res = self.gate_json("aaa1111", "--task-key", "pr-typo")
        self.assertEqual(code, 1)
        self.assertIn("no workers found for task_key 'pr-typo'", res["reasons"])

    def test_17_same_second_tie_later_guard_wins(self):
        self.job("w1", "worker", "codex", "gpt-6.2-astra", "aaa1111")
        self.job("g1", "guard", "agy", "gemini-4-neon-high", "aaa1111", verdict="PASS")
        self.job("g2", "guard", "agy", "gemini-4-neon-high", "aaa1111", verdict="ISSUES")
        code, res = self.gate_json()
        self.assertEqual((code, res["guard_id"], res["verdict"]), (1, "g2", "ISSUES"))

    def test_18_stamped_family_is_normalized(self):
        self.job("w1", "worker", "agy", "mystery", "aaa1111", family="Claude ")
        self.job("w2", "worker", "codex", "gpt-6.2-astra", "aaa1111", family="   ")
        self.job("g1", "guard", "claude", "fable", "aaa1111", verdict="PASS")
        code, res = self.gate_json()
        self.assertEqual((code, res["worker_families"]), (1, ["claude", "openai"]))

    def test_events_unreadable_exits_2(self):
        self.assertEqual(self.gate("aaa1111", "--events", self.work).returncode, 2)
        self.assertEqual(self.gate("aaa1111").returncode, 1)  # empty -> blocked


if __name__ == "__main__":
    unittest.main()
