"""End-to-end tests for wait_gate.py, run.py and status.py."""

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


def utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class SwarmToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name)
        self.events = self.work / "events.jsonl"
        self.env = dict(os.environ, MUSE_SWARM_EVENTS=str(self.events))

    def script(self, name, *args, timeout=60):
        return subprocess.run(
            [sys.executable, str(SCRIPTS / name), *map(str, args)],
            capture_output=True, text=True, env=self.env, timeout=timeout)

    def run_job(self, *args, timeout=60):
        return self.script("run.py", *args, timeout=timeout)

    def status(self, *args):
        return self.script("status.py", *args)

    def job_states(self, *args):
        proc = self.status("--json", *args)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return {job["id"]: job for job in json.loads(proc.stdout)["jobs"]}

    def read_events(self):
        if not self.events.exists():
            return []
        return [json.loads(line)
                for line in self.events.read_text().splitlines() if line.strip()]

    def launch_args(self, log, *extra, role="worker", model="test-model",
                    client=None):
        args = ["--role", role, "--model", model,
                "--repo", "musetee/muse-swarm", "--sha", "f0223da",
                "--log", log]
        if client is not None:
            args += ["--client", client]
        return [*args, *extra]

    # --- wait_gate.py -----------------------------------------------------

    def test_missing_gate_fails_fast(self):
        start = time.monotonic()
        proc = self.script("wait_gate.py", "--gate",
                           self.work / "no-such-gate.sh",
                           "--deadline", 30, "--interval", 1)
        self.assertLess(time.monotonic() - start, 10)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("does not exist", proc.stderr)

    def test_non_executable_gate_fails_fast(self):
        gate = self.work / "gate.sh"
        gate.write_text("#!/bin/sh\nexit 0\n")
        start = time.monotonic()
        proc = self.script("wait_gate.py", "--gate", gate, "--deadline", 30)
        self.assertLess(time.monotonic() - start, 10)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("executable", proc.stderr)

    def test_gate_wait_retries_until_deadline(self):
        counter = self.work / "calls"
        gate = self.work / "gate.py"
        gate.write_text(
            "import sys\n"
            f"open({str(counter)!r}, 'a').write('x')\n"
            "print('load 99.0/8 cores, IO full avg10 0%, wait')\n"
            "sys.exit(1)\n")
        start = time.monotonic()
        proc = self.script("wait_gate.py", "--gate", gate,
                           "--deadline", 1.2, "--interval", 0.3)
        elapsed = time.monotonic() - start
        self.assertEqual(proc.returncode, 124)
        self.assertGreaterEqual(elapsed, 1.2)
        self.assertGreaterEqual(len(counter.read_text()), 3)

    def test_gate_dispatch_passes_immediately(self):
        gate = self.work / "gate.py"
        gate.write_text("print('load 0.1/8 cores, IO avg10 0%, dispatch')\n")
        start = time.monotonic()
        proc = self.script("wait_gate.py", "--gate", gate,
                           "--deadline", 30, "--interval", 1)
        self.assertLess(time.monotonic() - start, 10)
        self.assertEqual(proc.returncode, 0)

    def test_gate_error_stops_without_retry(self):
        counter = self.work / "calls"
        gate = self.work / "gate.py"
        gate.write_text(
            "import sys\n"
            f"open({str(counter)!r}, 'a').write('x')\n"
            "sys.exit('Cannot check dispatch load: boom')\n")
        proc = self.script("wait_gate.py", "--gate", gate,
                           "--deadline", 30, "--interval", 0.2)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(len(counter.read_text()), 1)

    # --- run.py -----------------------------------------------------------

    def test_command_not_found_fails_fast(self):
        start = time.monotonic()
        proc = self.run_job(*self.launch_args(
            self.work / "t.log", "--timeout", 60, "--id", "badcmd",
            "--", "no-such-command-xyz-123"))
        self.assertLess(time.monotonic() - start, 10)
        self.assertNotEqual(proc.returncode, 0)
        events = self.read_events()
        starts = [e for e in events if e["type"] == "start"]
        ends = [e for e in events if e["type"] == "end"]
        self.assertEqual(len(starts), 1)
        self.assertIsNone(starts[0]["pid"])
        self.assertEqual(ends[0]["status"], "failed")
        self.assertEqual(self.job_states()["badcmd"]["state"], "failed")

    def test_no_output_kills_no_start(self):
        log = self.work / "quiet.log"
        proc = self.run_job(*self.launch_args(
            log, "--timeout", 60, "--first-output", 1.5, "--id", "quiet",
            "--", sys.executable, "-c", "import time; time.sleep(60)"),
            timeout=30)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(self.job_states()["quiet"]["state"], "no-start")
        pid = next(e for e in self.read_events()
                   if e["type"] == "start")["pid"]
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)

    def test_ok_job_emits_beats(self):
        code = ("import time\n"
                "for i in range(6):\n"
                "    print('line', i, flush=True)\n"
                "    time.sleep(0.4)\n")
        proc = self.run_job(*self.launch_args(
            self.work / "ok.log", "--timeout", 30, "--first-output", 10,
            "--beat-interval", 0.5, "--id", "okjob",
            "--", sys.executable, "-c", code))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        beats = [e for e in self.read_events() if e["type"] == "beat"]
        self.assertGreaterEqual(len(beats), 1)
        job = self.job_states()["okjob"]
        self.assertEqual(job["state"], "ok")
        self.assertEqual(job["exit"], 0)

    def test_timeout_kills_process_group(self):
        code = "import time; print('up', flush=True); time.sleep(120)"
        proc = self.run_job(*self.launch_args(
            self.work / "to.log", "--timeout", 1.5, "--first-output", 30,
            "--id", "slowjob", "--", sys.executable, "-c", code), timeout=30)
        self.assertEqual(proc.returncode, 124)
        self.assertEqual(self.job_states()["slowjob"]["state"], "timeout")
        events = self.read_events()
        end = next(e for e in events if e["type"] == "end")
        self.assertEqual(end["exit"], 124)
        pid = next(e for e in events if e["type"] == "start")["pid"]
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)

    def test_stalled_job_reported(self):
        code = "import time; print('ready', flush=True); time.sleep(120)"
        log = self.work / "stall.log"
        proc = subprocess.Popen(
            [sys.executable, str(SCRIPTS / "run.py"),
             *map(str, self.launch_args(
                 log, "--timeout", 60, "--first-output", 30,
                 "--beat-interval", 0.4, "--id", "stalljob",
                 "--", sys.executable, "-c", code))],
            env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                if self.events.exists() and log.exists() \
                        and log.stat().st_size > 0:
                    break
                time.sleep(0.1)
            else:
                self.fail("worker produced no output")
            time.sleep(1.6)
            job = self.job_states("--stall", 1)["stalljob"]
            self.assertEqual(job["state"], "stalled")
            text = self.status("--stall", 1)
            self.assertIn("stalled", text.stdout)
        finally:
            starts = [e for e in self.read_events() if e["type"] == "start"]
            if starts:
                try:
                    os.killpg(starts[0]["pid"], signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
            proc.wait(timeout=15)

    def test_gone_pid_reported(self):
        helper = subprocess.Popen([sys.executable, "-c", "pass"])
        dead_pid = helper.pid
        helper.wait()
        self.events.write_text(json.dumps({
            "type": "start", "id": "ghost", "role": "worker",
            "model": "m", "repo": "r", "sha": "s",
            "log": str(self.work / "g.log"), "pid": dead_pid,
            "cmd": ["x"], "at": utc_now()}) + "\n")
        self.assertEqual(self.job_states()["ghost"]["state"], "gone")

    def test_zombie_end_after_stopped_stays_stopped(self):
        now = utc_now()
        self.events.write_text("".join(json.dumps(r) + "\n" for r in (
            {"type": "start", "id": "z", "role": "worker", "pid": None, "at": now},
            {"type": "end", "id": "z", "exit": 143, "status": "stopped", "at": now},
            {"type": "end", "id": "z", "exit": 0, "status": "ok", "at": now})))
        self.assertEqual(self.job_states("--all")["z"]["state"], "stopped")

    def test_reused_pid_is_gone_not_running(self):
        tail = Path(f"/proc/{os.getpid()}/stat").read_text().rpartition(")")[2]
        real = int(tail.split()[19])
        now = utc_now()
        self.events.write_text("".join(json.dumps(r) + "\n" for r in (
            {"type": "start", "id": "reused", "role": "worker", "pid": os.getpid(),
             "pid_starttime": real + 1, "at": now},
            {"type": "start", "id": "same", "role": "worker", "pid": os.getpid(),
             "pid_starttime": real, "at": now})))
        jobs = self.job_states("--all", "--stall", 0)
        self.assertEqual(jobs["reused"]["state"], "gone")
        self.assertIn(jobs["same"]["state"], {"running", "stalled"})

    def test_concurrent_appends_stay_intact(self):
        procs = []
        for index in range(4):
            procs.append(subprocess.Popen(
                [sys.executable, str(SCRIPTS / "run.py"),
                 *map(str, self.launch_args(
                     self.work / f"c{index}.log", "--timeout", 30,
                     "--first-output", 10, "--id", f"job{index}",
                     "--", sys.executable, "-c",
                     "import time; print('hi', flush=True); "
                     "time.sleep(0.3)"))],
                env=self.env, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL))
        for proc in procs:
            self.assertEqual(proc.wait(timeout=30), 0)
        lines = self.events.read_text().splitlines()
        parsed = [json.loads(line) for line in lines if line.strip()]
        self.assertEqual(len(parsed), len(lines))
        for index in range(4):
            job_id = f"job{index}"
            starts = [e for e in parsed
                      if e.get("id") == job_id and e["type"] == "start"]
            ends = [e for e in parsed
                    if e.get("id") == job_id and e["type"] == "end"]
            self.assertEqual(len(starts), 1, job_id)
            self.assertEqual(len(ends), 1, job_id)
            self.assertEqual(ends[0]["status"], "ok", job_id)
        jobs = self.job_states("--all")
        for index in range(4):
            self.assertEqual(jobs[f"job{index}"]["state"], "ok")

    def test_cmd_redaction(self):
        proc = self.run_job(*self.launch_args(
            self.work / "r.log", "--timeout", 30, "--first-output", 10,
            "--id", "redact", "--", sys.executable, "-c", "pass",
            "--token", "s3cr3t-value", "API_KEY=hunter2",
            "-H", "Authorization: Bearer xyz", "-H", "X-Normal: keep"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        cmd = next(e for e in self.read_events()
                   if e["type"] == "start")["cmd"]
        joined = " ".join(cmd)
        self.assertNotIn("s3cr3t-value", joined)
        self.assertNotIn("hunter2", joined)
        self.assertNotIn("Bearer xyz", joined)
        self.assertIn("X-Normal: keep", cmd)
        self.assertIn("<redacted>", joined)

    def test_same_role_model_switch_keeps_history(self):
        for job_id, model in (("job-a", "swe-2-max"),
                              ("job-b", "swe-2-high")):
            proc = self.run_job(*self.launch_args(
                self.work / f"{job_id}.log", "--timeout", 30,
                "--first-output", 10, "--id", job_id,
                "--", sys.executable, "-c", "print('hi')",
                client="devin", model=model))
            self.assertEqual(proc.returncode, 0, proc.stderr)
        jobs = self.job_states("--all")
        for job_id, model in (("job-a", "swe-2-max"),
                              ("job-b", "swe-2-high")):
            job = jobs[job_id]
            self.assertEqual(job["role"], "worker")
            self.assertEqual(job["role_label"], "工蜂")
            self.assertEqual(job["client"], "devin")
            self.assertEqual(job["model"], model)

    def test_client_defaults_to_command_basename(self):
        proc = self.run_job(*self.launch_args(
            self.work / "d.log", "--timeout", 30, "--first-output", 10,
            "--id", "defclient", "--", sys.executable, "-c",
            "print('hi')"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        name = Path(sys.executable).name
        start = next(e for e in self.read_events() if e["type"] == "start")
        self.assertEqual(start["client"], name)
        self.assertEqual(self.job_states()["defclient"]["client"], name)

    # --- status.py --------------------------------------------------------

    def test_role_labels_and_legacy_client(self):
        labels = {"queen": "蜂后", "worker": "工蜂",
                  "guard": "守卫蜂", "scout": "侦察蜂"}
        for role in labels:
            proc = self.run_job(*self.launch_args(
                self.work / f"{role}.log", "--timeout", 30,
                "--first-output", 10, "--id", f"r-{role}",
                "--", sys.executable, "-c", "print('hi')", role=role))
            self.assertEqual(proc.returncode, 0, proc.stderr)
        # start record written before the client field existed
        with self.events.open("a") as fh:
            fh.write(json.dumps({
                "type": "start", "id": "legacy", "role": "worker",
                "model": "m", "repo": "r", "sha": "s",
                "log": str(self.work / "l.log"), "pid": None,
                "cmd": ["x"], "at": utc_now()}) + "\n")
            fh.write(json.dumps({
                "type": "end", "id": "legacy", "exit": 0,
                "status": "ok", "at": utc_now()}) + "\n")
        jobs = self.job_states("--all")
        for role, label in labels.items():
            job = jobs[f"r-{role}"]
            self.assertEqual(job["role"], role)
            self.assertEqual(job["role_label"], label)
        self.assertIsNone(jobs["legacy"]["client"])
        text = self.status("--all")
        self.assertEqual(text.returncode, 0, text.stderr)
        for label in labels.values():
            self.assertIn(label, text.stdout)
        self.assertIn("client", text.stdout)

    def test_missing_events_file_is_empty_not_error(self):
        proc = self.status("--json")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(json.loads(proc.stdout), {"version": 1, "jobs": []})
        self.assertEqual(self.status().returncode, 0)

    def test_cli_offline_legacy_and_model_switch_contract(self):
        now = utc_now()
        records = [
            # minimal legacy record: no client/repo/sha, unknown custom role
            {"type": "start", "id": "legacy", "role": "custom-role",
             "at": now},
            {"type": "end", "id": "legacy", "exit": 0,
             "status": "ok", "at": now},
            # same role dispatched twice with different requested models
            {"type": "start", "id": "job-a", "role": "worker",
             "client": "devin", "model": "swe-2-max",
             "repo": "musetee/muse-swarm", "sha": "aaaaaaa",
             "log": str(self.work / "a.log"), "pid": None,
             "cmd": ["x"], "at": now},
            {"type": "end", "id": "job-a", "exit": 0,
             "status": "ok", "at": now},
            {"type": "start", "id": "job-b", "role": "worker",
             "client": "devin", "model": "swe-2-high",
             "repo": "musetee/muse-swarm", "sha": "bbbbbbb",
             "log": str(self.work / "b.log"), "pid": None,
             "cmd": ["x"], "at": now},
            {"type": "end", "id": "job-b", "exit": 0,
             "status": "ok", "at": now},
        ]
        legacy = self.work / "legacy-events.jsonl"
        legacy.write_text(
            "\n".join(json.dumps(record) for record in records)
            + "\nthis is not json {{{\n\n")

        # --events alone selects the file: no MUSE_SWARM_EVENTS, empty XDG dir
        env = {key: value for key, value in os.environ.items()
               if key != "MUSE_SWARM_EVENTS"}
        env["XDG_STATE_HOME"] = str(self.work / "empty-xdg")
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS / "status.py"),
             "--events", str(legacy), "--json", "--all"],
            capture_output=True, text=True, env=env, timeout=60)

        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["version"], 1)
        jobs = {job["id"]: job for job in payload["jobs"]}
        self.assertEqual(set(jobs), {"legacy", "job-a", "job-b"})

        keys = {"id", "role", "role_label", "client", "model", "family", "repo",
                "sha", "task_key", "dispatch_seq", "started", "last_output", "idle_seconds", "state",
                "pid", "exit", "verdict"}
        for job in jobs.values():
            self.assertEqual(set(job), keys)

        old = jobs["legacy"]
        self.assertIsNone(old["client"])
        self.assertIsNone(old["repo"])
        self.assertIsNone(old["sha"])
        self.assertEqual(old["role_label"], "custom-role")
        self.assertEqual(old["state"], "ok")
        self.assertEqual(old["exit"], 0)

        for job_id, model in (("job-a", "swe-2-max"),
                              ("job-b", "swe-2-high")):
            job = jobs[job_id]
            self.assertEqual(job["model"], model)
            self.assertEqual(job["role_label"], "工蜂")
            self.assertEqual(job["client"], "devin")


if __name__ == "__main__":
    unittest.main()
