"""Tests for process-group cleanup in run.py and the new stop.py."""

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

QUEEN = Path(__file__).resolve().parents[1]
SCRIPTS = QUEEN / "scripts"

GRANDCHILD = (
    "import subprocess, sys, time\n"
    "g = subprocess.Popen([sys.executable, '-c',\n"
    "                      'import time; time.sleep(300)'])\n"
    "print(f'grand={g.pid}', flush=True)\n"
    "time.sleep(300)\n")


def utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def starttime_of(pid):
    tail = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2]
    return int(tail.split()[19])


class CleanupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name)
        self.events = self.work / "events.jsonl"
        self.env = dict(os.environ, MUSE_SWARM_EVENTS=str(self.events))
        self.procs = []

    def tearDown(self):
        for proc in self.procs:
            if proc.poll() is None:
                proc.terminate()  # lets run.py clean its own group first
        for proc in self.procs:
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=15)
        for event in self.read_events():
            pgid = event.get("pgid")
            if event.get("type") == "start" and isinstance(pgid, int):
                try:
                    os.killpg(pgid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass

    def script(self, name, *args, timeout=60):
        return subprocess.run(
            [sys.executable, str(SCRIPTS / name), *map(str, args)],
            capture_output=True, text=True, env=self.env, timeout=timeout)

    def stop_task(self, task_id, *extra):
        return self.script("stop.py", task_id, *extra)

    def job_states(self):
        proc = self.script("status.py", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return {job["id"]: job for job in json.loads(proc.stdout)["jobs"]}

    def read_events(self):
        if not self.events.exists():
            return []
        return [json.loads(line)
                for line in self.events.read_text().splitlines()
                if line.strip()]

    def launch_args(self, log, *extra, role="worker", model="test-model"):
        return ["--role", role, "--model", model,
                "--repo", "musetee/muse-swarm", "--sha", "f0223da",
                "--log", log, *extra]

    def start_run(self, task_id, code, *extra):
        log = self.work / f"{task_id}.log"
        proc = subprocess.Popen(
            [sys.executable, str(SCRIPTS / "run.py"),
             *map(str, self.launch_args(
                 log, "--timeout", 300, "--first-output", 30,
                 "--id", task_id, *extra, "--",
                 sys.executable, "-c", code))],
            env=self.env, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL)
        self.procs.append(proc)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            starts = [e for e in self.read_events()
                      if e.get("id") == task_id and e["type"] == "start"]
            if starts:
                return proc, starts[0], log
            time.sleep(0.1)
        self.fail(f"run.py wrote no start event for {task_id}")

    def wait_dead(self, pid, timeout=10):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return True
            try:
                tail = Path(f"/proc/{pid}/stat").read_text()
                if tail.rpartition(")")[2].split()[0] == "Z":
                    return True
            except OSError:
                return True
            time.sleep(0.05)
        return False

    def wait_group_dead(self, pgid, timeout=10):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                os.killpg(pgid, 0)
            except ProcessLookupError:
                return True
            except PermissionError:
                return True
            time.sleep(0.05)
        return False

    def grandchild_pid(self, log, timeout=10):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if log.exists():
                for line in log.read_text().splitlines():
                    if line.startswith("grand="):
                        return int(line.split("=")[1])
            time.sleep(0.1)
        self.fail("child never reported its grandchild pid")

    # --- run.py: normal exit reaps the whole group ------------------------

    def test_normal_exit_reaps_leftover_group(self):
        log = self.work / "ok.log"
        proc = self.script(
            "run.py",
            *self.launch_args(log, "--timeout", 30, "--first-output", 10,
                              "--id", "cleanexit", "--",
                              sys.executable, "-c",
                              "import subprocess, sys\n"
                              "g = subprocess.Popen([sys.executable, '-c',\n"
                              "  'import time; time.sleep(300)'])\n"
                              "print(f'grand={g.pid}', flush=True)\n"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        end = next(e for e in self.read_events() if e["type"] == "end")
        self.assertEqual(end["status"], "ok")
        self.assertEqual(end["exit"], 0)
        grand = self.grandchild_pid(log)
        self.assertTrue(self.wait_dead(grand), "grandchild still alive")
        pid = next(e for e in self.read_events()
                   if e["type"] == "start")["pid"]
        self.assertTrue(self.wait_group_dead(pid),
                        "process group still has members")

    # --- run.py: SIGTERM / SIGINT stop the whole group --------------------

    def test_signal_stops_run_and_group(self):
        for signum, want_exit in ((signal.SIGTERM, 143),
                                  (signal.SIGINT, 130)):
            with self.subTest(signum=signum):
                task_id = f"sig{signum}"
                proc, start, log = self.start_run(task_id, GRANDCHILD)
                grand = self.grandchild_pid(log)
                os.kill(proc.pid, signum)
                self.assertEqual(proc.wait(timeout=15), want_exit)
                ends = [e for e in self.read_events()
                        if e.get("id") == task_id and e["type"] == "end"]
                self.assertEqual(ends[-1]["status"], "stopped")
                self.assertEqual(ends[-1]["exit"], want_exit)
                self.assertTrue(self.wait_dead(start["pid"]),
                                "child still alive")
                self.assertTrue(self.wait_dead(grand),
                                "grandchild still alive")
                self.assertTrue(self.wait_group_dead(start["pgid"]),
                                "process group still has members")

    # --- stop.py -----------------------------------------------------------

    def test_stop_kills_group_then_idempotent(self):
        proc, start, log = self.start_run("target", GRANDCHILD)
        grand = self.grandchild_pid(log)
        self.assertEqual(start["pgid"], start["pid"])
        self.assertEqual(start["pid_starttime"],
                         starttime_of(start["pid"]))

        first = self.stop_task("target", "--grace", 2)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(proc.wait(timeout=15), 143)
        self.assertTrue(self.wait_dead(start["pid"]), "child still alive")
        self.assertTrue(self.wait_dead(grand), "grandchild still alive")
        self.assertTrue(self.wait_group_dead(start["pgid"]))
        self.assertEqual(self.job_states()["target"]["state"], "stopped")

        ends = [e for e in self.read_events()
                if e.get("id") == "target" and e["type"] == "end"]
        self.assertTrue(ends)
        for event in ends:
            self.assertEqual(event["status"], "stopped")
        second = self.stop_task("target")
        self.assertEqual(second.returncode, 0, second.stderr)
        ends_after = [e for e in self.read_events()
                      if e.get("id") == "target" and e["type"] == "end"]
        self.assertEqual(len(ends_after), len(ends))

    def test_stop_refuses_recycled_pid(self):
        helper = subprocess.Popen([sys.executable, "-c",
                                   "import time; time.sleep(60)"])
        self.procs.append(helper)
        real_starttime = starttime_of(helper.pid)
        self.events.write_text(json.dumps({
            "type": "start", "id": "forged", "role": "worker",
            "model": "m", "repo": "r", "sha": "s",
            "log": str(self.work / "f.log"), "pid": helper.pid,
            "pgid": helper.pid, "pid_starttime": real_starttime + 1,
            "cmd": ["x"], "at": utc_now()}) + "\n")
        proc = self.stop_task("forged")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("refus", proc.stderr)
        self.assertFalse(self.wait_dead(helper.pid, timeout=1),
                         "stop.py signaled a recycled pid")
        self.assertFalse([e for e in self.read_events()
                          if e["type"] == "end"])

    def test_stop_gone_task_marks_stopped(self):
        helper = subprocess.Popen([sys.executable, "-c", "pass"])
        dead_pid = helper.pid
        helper.wait()
        self.events.write_text(json.dumps({
            "type": "start", "id": "ghost", "role": "worker",
            "model": "m", "repo": "r", "sha": "s",
            "log": str(self.work / "g.log"), "pid": dead_pid,
            "pgid": dead_pid, "pid_starttime": None,
            "cmd": ["x"], "at": utc_now()}) + "\n")
        proc = self.stop_task("ghost")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        end = next(e for e in self.read_events() if e["type"] == "end")
        self.assertIsNone(end["exit"])
        self.assertEqual(end["status"], "stopped")
        self.assertEqual(self.job_states()["ghost"]["state"], "stopped")

    def test_stop_unknown_task_fails(self):
        proc = self.stop_task("no-such-task")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("no-such-task", proc.stderr)


if __name__ == "__main__":
    unittest.main()
