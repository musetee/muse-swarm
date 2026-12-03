"""Parity check: the decision playground must agree with the real scripts.

docs/queen_decision_playground.html carries a hand-ported JavaScript copy of
route.py, status.py and verdict.py in its <script id="core"> block. This test
feeds both sides the same random scenarios and fails on any difference, so a
rule change in the scripts cannot leave the page silently wrong: when it goes
red, port the same change into that block.

Skipped when node or the page is absent (queen/ used on its own).
"""
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT / "docs" / "queen_decision_playground.html"
sys.path.insert(0, str(ROOT / "queen" / "scripts"))
import route  # noqa: E402
import status  # noqa: E402
import verdict  # noqa: E402

CASES = 600
NOW = datetime(2026, 12, 2, 10, 0, 0)
BASE, SLOT = 1_800_000_000, 1800  # the page's timeline: job i starts at i * SLOT
SHAS = ["a1b2c3d", "e4f5a6b"]
FAMILIES = ["claude", "openai", "gemini", "devin"]
METERED = ("claude", "codex", "agy_gemini", "agy_claude")
CHANNELS = [(p["client"], p["model"]) for p in route.DEFAULT_POOLS] + [
    ("devin", "gemini-4-neon-high"), ("claude", "claude-sonnet-5-5"), ("agy", "swe-2"),
    ("gemini", "mystery"), ("codex", "o-mini"), ("agy_gemini", "x"), ("unknown", "thing"), ("", "")]

# Runs the page's core block under node and reports every scenario it answers differently.
CHECKER = r"""
const fs = require('fs'), assert = require('assert');
const [pagePath, casesPath] = process.argv.slice(1);
const code = fs.readFileSync(pagePath, 'utf8').match(/<script id="core">([\s\S]*?)<\/script>/)[1];
const core = new Function(code + '\nreturn {route, resolveFamily, buildJobs, checkMergeGate, POOL_CFGS, K_DEFAULT};')();
const cases = JSON.parse(fs.readFileSync(casesPath, 'utf8'));
const bad = {route: [], gate: [], family: []};
const same = (kind, i, got, want) => {
  try { assert.deepStrictEqual(got, want); } catch (e) { bad[kind].push({case: i, got, want}); }
};
cases.route.forEach((c, i) => {
  const r = core.route(c.cfg, c.quota, c.opts, core.K_DEFAULT);
  same('route', i, {pick: r.pick ? r.pick.pool : null, stop_reason: r.stop_reason, queen: r.queen_health,
    exit: r.exit, ranked: r.ranked.map(x => [x.pool, x.score, x.state])}, c.want);
});
cases.gate.forEach((c, i) => {
  const jobs = core.buildJobs(c.specs, c.stall);
  const {x, ...res} = core.checkMergeGate(jobs, c.sha, c.opts, c.pools);
  same('gate', i, {states: Object.fromEntries(jobs.map(j => [j.id, j.state])), res}, c.want);
});
cases.family.forEach((c, i) => same('family', i, core.resolveFamily(c.client, c.model, c.pools).family, c.want));
const slim = p => ({id: p.id, label: p.label, client: p.client, family: p.family, model: p.model, roles: p.roles, enabled: p.enabled});
console.log(JSON.stringify({bad, builtin: core.POOL_CFGS.builtin.pools.map(slim), floors: core.POOL_CFGS.builtin.floors}));
"""


def _iso(ts):
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def _pool_variant(rnd):
    """The built-in pool, shuffled and with switches flipped, so order and `enabled` are exercised."""
    cfg = route.builtin_pool_config()
    rnd.shuffle(cfg["pools"])
    for pool in cfg["pools"]:
        if rnd.random() < 0.25:
            pool["enabled"] = not pool["enabled"]
    if rnd.random() < 0.3:
        cfg["floors"] = {"r5h": float(rnd.choice([0, 5, 10, 20])), "r7d": float(rnd.choice([0, 5, 10, 20]))}
    return cfg


def _pct(rnd):
    roll = rnd.random()
    if roll < 0.12:
        return None  # no reading for this window
    if roll < 0.45:
        return float(rnd.choice([0, 3, 4, 5, 6, 8, 9, 10, 12, 13, 19, 20, 21]))  # around every threshold
    return float(rnd.randint(0, 100))


def _quota_payload(quota):
    def rows(name_5h, name_7d, q):
        out = []
        if q["r5h"] is not None:
            out.append([name_5h, f"{q['r5h']}%", (NOW + timedelta(hours=q["h5"])).strftime("%m-%d %H:%M")])
        if q["r7d"] is not None:
            out.append([name_7d, f"{q['r7d']}%", ""])
        return out
    return {"observed_at": "parity", "sections": [
        {"heading": "claude", "rows": rows("Session 5h", "Weekly 7d", quota["claude"])},
        {"heading": "codex", "rows": rows("Session 5h", "Weekly 7d", quota["codex"])},
        {"heading": "antigravity", "rows": rows("Gemini 5h", "Gemini 7d", quota["agy_gemini"])
         + rows("Claude 5h", "Claude 7d", quota["agy_claude"])}]}


def route_case(rnd):
    cfg = _pool_variant(rnd)
    quota = {k: {"r5h": _pct(rnd), "r7d": _pct(rnd), "h5": rnd.randint(1, 20) / 4} for k in METERED}
    pick = lambda items, p: [x for x in items if rnd.random() < p]  # noqa: E731
    opts = {"role": rnd.choice(route.ROLES),
            "allowed": pick([p["id"] for p in cfg["pools"]] + ["agy"], 0.3) if rnd.random() < 0.25 else [],
            "exFamily": pick(FAMILIES, 0.3) if rnd.random() < 0.5 else [],
            "exClient": pick(["claude", "codex", "agy", "devin"], 0.25) if rnd.random() < 0.3 else []}
    payload = _quota_payload(quota)
    res = route.route(payload, opts["role"], ",".join(opts["allowed"]) or None, now=NOW,
                      exclude_family=",".join(opts["exFamily"]) or None,
                      exclude_client=",".join(opts["exClient"]) or None, pool_config=cfg)
    return {"cfg": cfg, "quota": route.extract_pools(payload, NOW), "opts": opts, "want": {
        "pick": res["pick"]["pool"] if res["pick"] else None, "stop_reason": res["stop_reason"],
        "queen": res["queen_health"], "exit": route.exit_code(res),
        "ranked": [[r["pool"], r["score"], r["state"]] for r in res["ranked"]]}}


def gate_case(rnd):
    cfg = _pool_variant(rnd)
    count = rnd.randint(0, 6)
    now = BASE + count * SLOT
    stall = rnd.choice([900, 900, 300, 1500])
    specs, events = [], []
    for i in range(count):
        client, model = rnd.choice(CHANNELS[:10])
        scene = rnd.choice(["ok", "ok", "ok", "failed", "timeout", "no-start", "stopped", "alive", "gone"])
        role = rnd.choice(["worker", "guard"])
        spec = {"id": f"j{i + 1}", "role": role, "client": client, "model": model, "sha": rnd.choice(SHAS),
                "task_key": rnd.choice([None, None, "T1", "T2"]),
                "end": None if scene in ("alive", "gone") else scene, "alive": scene == "alive",
                "idle": rnd.choice([0, 60, 300, 899, 900, 901, 1200, 1500, 1800]),
                "verdict": rnd.choice(["PASS", "PASS", "ISSUES", "BLOCKED", None]) if role == "guard" else None}
        specs.append(spec)
        started = BASE + i * SLOT
        start = {"type": "start", "id": spec["id"], "role": role, "client": client, "model": model,
                 "repo": "muse-swarm", "sha": spec["sha"], "dispatch_seq": i + 1, "at": _iso(started),
                 "pid": os.getpid() if spec["alive"] else None}  # this process is alive; None is not
        if spec["task_key"]:
            start["task_key"] = spec["task_key"]
        events.append(start)
        if spec["end"]:
            events.append({"type": "beat", "id": spec["id"], "at": _iso(started + 1200)})
            end = {"type": "end", "id": spec["id"], "status": spec["end"], "at": _iso(started + 1500)}
            if spec["verdict"]:
                end["verdict"] = spec["verdict"]
            events.append(end)
        else:
            events.append({"type": "beat", "id": spec["id"], "at": _iso(now - spec["idle"])})
    sha = rnd.choice(SHAS)
    opts = {"allowSameVendor": rnd.random() < 0.25, "taskKey": rnd.choice([None, None, None, "T1", "T2"])}
    res = verdict.check_merge_gate(events, "muse-swarm", sha, now=now, stall=stall,
                                   allow_same_vendor=opts["allowSameVendor"], task_key=opts["taskKey"],
                                   pool_cfg=cfg)
    states = {j["id"]: j["state"] for j in status.build_jobs(events, now, stall)}
    return {"pools": cfg["pools"], "specs": specs, "stall": stall, "sha": sha, "opts": opts,
            "want": {"states": states, "res": res}}


@unittest.skipUnless(shutil.which("node") and PAGE.is_file(), "needs node and docs/queen_decision_playground.html")
class PlaygroundParityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rnd = random.Random(20261202)
        pools = route.builtin_pool_config()["pools"]
        cases = {"route": [route_case(rnd) for _ in range(CASES)],
                 "gate": [gate_case(rnd) for _ in range(CASES)],
                 "family": [{"client": c, "model": m, "pools": pools, "want": route.resolve_family(c, m, {"pools": pools})}
                            for c, m in CHANNELS]}
        cls.cases = cases
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cases.json"
            path.write_text(json.dumps(cases), encoding="utf-8")
            out = subprocess.run(["node", "-e", CHECKER, str(PAGE), str(path)],
                                 capture_output=True, text=True, timeout=120)
        if out.returncode != 0:
            raise AssertionError(f"the page's core block failed to run under node:\n{out.stderr}")
        cls.report = json.loads(out.stdout)

    def assert_no_diff(self, kind):
        bad = self.report["bad"][kind]
        if bad:
            first = bad[0]
            self.fail(f"{len(bad)} of {len(self.cases[kind])} {kind} scenarios differ between the page and "
                      f"the real scripts; port the rule change into <script id=\"core\"> of {PAGE.name}.\n"
                      f"first: {json.dumps(self.cases[kind][first['case']], ensure_ascii=False)[:900]}\n"
                      f"page answered: {json.dumps(first['got'], ensure_ascii=False)[:600]}")

    def test_route_matches_route_py(self):
        self.assert_no_diff("route")

    def test_merge_gate_matches_verdict_and_status_py(self):
        self.assert_no_diff("gate")

    def test_family_matches_resolve_family(self):
        self.assert_no_diff("family")

    def test_scenarios_cover_every_outcome(self):
        exits = {c["want"]["exit"] for c in self.cases["route"]}
        self.assertEqual(exits, {route.EXIT_OK, route.EXIT_QUEEN_HANDOFF, route.EXIT_POOL_EXHAUSTED})
        outcomes = {c["want"]["res"]["ok"] for c in self.cases["gate"]}
        self.assertEqual(outcomes, {True, False})

    def test_builtin_pool_on_the_page_is_the_scripts_builtin_pool(self):
        want = route.builtin_pool_config()
        keys = ("id", "label", "client", "family", "model", "roles", "enabled")
        self.assertEqual(self.report["builtin"], [{k: p[k] for k in keys} for p in want["pools"]])
        self.assertEqual({k: float(v) for k, v in self.report["floors"].items()}, want["floors"])


if __name__ == "__main__":
    unittest.main()
