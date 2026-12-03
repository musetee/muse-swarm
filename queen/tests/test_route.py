"""Offline unit tests for queen/scripts/route.py quota-aware router."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import route  # noqa: E402


def sample_payload(claude_7d="2%", codex_5h="88%", codex_7d="44%",
                   agy_g5="25%", agy_g7="37%", agy_c5="75%", agy_c7="47%"):
    return {
        "observed_at": "2026-12-01T02:15:00+01:00",
        "sections": [
            {"heading": "claude", "rows": [
                ["Session 5h", "100%", "12-01 03:59 CET", "12-01 02:15 CET"],
                ["Weekly 7d", claude_7d, "12-01 03:59 CET", "12-01 02:15 CET"],
            ]},
            {"heading": "codex", "rows": [
                ["Session 5h", codex_5h, "12-01 04:41 CET", "12-01 02:15 CET"],
                ["Weekly 7d", codex_7d, "12-07 02:06 CET", "12-01 02:15 CET"],
            ]},
            {"heading": "antigravity", "rows": [
                ["Gemini Models / Gemini 5-hour 5h", agy_g5, "12-01 04:03 CET", "12-01 02:15 CET"],
                ["Gemini weekly 7d", agy_g7, "12-07 03:03 CET", "12-01 02:15 CET"],
                ["Claude/GPT 5-hour 5h", agy_c5, "12-01 06:23 CET", "12-01 02:15 CET"],
                ["Claude and GPT / Claude/GPT weekly 7d", agy_c7, "12-07 04:14 CET", "12-01 02:15 CET"],
            ]},
        ],
    }


def pool_file(directory, pools=None, floors=None, name="model-pool.json"):
    """Write a version-1 model-pool.json; `pools` entries override built-in ones by id."""
    data = {"version": 1}
    if floors is not None:
        data["floors"] = floors
    if pools is not None:
        data["pools"] = pools
    path = Path(directory) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def by_pool(res):
    return {r["pool"]: r for r in res["ranked"]}


class RouteTests(unittest.TestCase):
    NOW = datetime(2026, 12, 1, 2, 15)

    def test_worker_prefers_codex_and_cools_down_low_weekly_claude(self):
        res = route.route(sample_payload(), "worker", allowed="claude,codex", now=self.NOW)
        self.assertEqual(res["pick"]["pool"], "codex")
        self.assertEqual(by_pool(res)["claude"]["score"], -1.0)
        self.assertIn("cooldown", by_pool(res)["claude"]["state"])

    def test_agy_protected_below_active_codex(self):
        res = route.route(sample_payload(codex_5h="60%", codex_7d="60%", agy_c5="95%", agy_c7="95%"),
                          "worker", now=self.NOW)
        self.assertEqual(res["pick"]["pool"], "codex")

    def test_queen_throttle_and_handoff_thresholds(self):
        th = route.route(sample_payload(agy_g5="18%"), "worker", now=self.NOW)
        self.assertEqual(th["queen_health"]["status"], "throttle")
        self.assertIsNotNone(th["pick"])

        ho = route.route(sample_payload(agy_g5="11%"), "worker", now=self.NOW)
        self.assertEqual(ho["queen_health"]["status"], "handoff_required")
        self.assertIsNone(ho["pick"])
        self.assertEqual(ho["stop_reason"], "queen_handoff_required")

    def test_queen_single_known_window_still_triggers_lifeline(self):
        def status(r5, r7):
            return route.queen_health({"agy_gemini": {"r5h": r5, "r7d": r7}})["status"]

        self.assertEqual(status(None, 1.0), "handoff_required")
        self.assertEqual(status(None, 8.0), "handoff_required")
        self.assertEqual(status(12.0, None), "handoff_required")
        self.assertEqual(status(15.0, None), "throttle")
        self.assertEqual(status(None, 50.0), "unknown")
        self.assertEqual(status(50.0, None), "unknown")
        self.assertEqual(status(None, None), "unknown")
        self.assertEqual(route.queen_health({})["status"], "unknown")
        self.assertEqual(status(50.0, 50.0), "ok")

        res = route.route(sample_payload(agy_g5="n/a", agy_g7="1%"), "worker", now=self.NOW)
        self.assertEqual(res["queen_health"]["status"], "handoff_required")
        self.assertIsNone(res["queen_health"]["r5h"])
        self.assertIsNone(res["pick"])
        self.assertEqual(route.exit_code(res), 3)


class WindowFallbackTests(unittest.TestCase):
    """(a) one missing quota window must not discard a pool that still has the other."""
    NOW = RouteTests.NOW

    def test_missing_5h_with_valid_7d_rescues_agy_claude(self):
        res = route.route(sample_payload(agy_c5="无数据", agy_c7="70.49%"), "worker",
                          allowed="agy", now=self.NOW)
        row = by_pool(res)["agy_claude"]
        self.assertIsNone(row["r5h"])
        self.assertEqual(row["state"], "agy-protected-7d")
        self.assertEqual(row["score"], round(70.49 / 24.0 * 0.15, 2))
        self.assertEqual(res["pick"]["pool"], "agy_claude")

    def test_missing_5h_uses_7d_over_24h_without_agy_discount(self):
        self.assertEqual(route.score_pool({"client": "codex", "r5h": None, "r7d": 48.0}),
                         (2.0, "active-7d"))

    def test_missing_5h_still_cools_down_on_low_7d(self):
        score, state = route.score_pool({"client": "agy", "r5h": None, "r7d": 5.0})
        self.assertEqual(score, -1.0)
        self.assertIn("cooldown", state)

    def test_missing_7d_uses_5h_over_hours_to_reset(self):
        self.assertEqual(route.score_pool({"client": "codex", "r5h": 60.0, "r7d": None, "h5": 2.0}),
                         (30.0, "active-5h"))
        score, state = route.score_pool({"client": "codex", "r5h": 4.0, "r7d": None, "h5": 2.0})
        self.assertEqual(score, -1.0)
        self.assertIn("cooldown", state)

    def test_both_windows_missing_is_unknown_quota(self):
        self.assertEqual(route.score_pool({"client": "codex", "r5h": None, "r7d": None}),
                         (-1.0, "unknown-quota"))
        res = route.route(sample_payload(agy_c5="无数据", agy_c7="无数据"), "worker",
                          allowed="agy_claude", now=self.NOW)
        self.assertEqual(by_pool(res)["agy_claude"]["state"], "unknown-quota")
        self.assertIsNone(res["pick"])

    def test_tiny_healthy_score_stays_selectable(self):
        score, state = route.score_pool({"client": "agy", "r5h": None, "r7d": 6.0})
        self.assertEqual(state, "agy-protected-7d")
        self.assertGreater(score, 0)


class ExcludeTests(unittest.TestCase):
    """(b) a guard must not land on the worker's own model family."""
    NOW = RouteTests.NOW

    def test_exclude_family_drops_claude_and_agy_claude(self):
        payload = sample_payload(claude_7d="80%")
        self.assertEqual(route.route(payload, "guard", now=self.NOW)["pick"]["pool"], "claude")

        res = route.route(payload, "guard", exclude_family="claude", now=self.NOW)
        for name in ("claude", "agy_claude"):
            self.assertEqual(by_pool(res)[name]["state"], "excluded-family(claude)")
            self.assertEqual(by_pool(res)[name]["score"], -1.0)
        self.assertEqual(res["pick"]["pool"], "codex")
        self.assertNotEqual(res["pick"]["family"], "claude")

    def test_exclude_family_wins_over_explicit_allowed(self):
        res = route.route(sample_payload(claude_7d="80%"), "guard", allowed="claude,agy_claude",
                          exclude_family="Claude", now=self.NOW)
        self.assertIsNone(res["pick"])
        self.assertEqual(res["stop_reason"], "safe_pool_exhausted")

    def test_exclude_several_families_and_client(self):
        res = route.route(sample_payload(claude_7d="80%"), "guard",
                          exclude_family="claude, openai", now=self.NOW)
        self.assertEqual(res["pick"]["pool"], "agy_gemini")

        res = route.route(sample_payload(), "guard", exclude_client="agy", now=self.NOW)
        self.assertEqual(by_pool(res)["agy_gemini"]["state"], "excluded-client(agy)")
        self.assertEqual(by_pool(res)["agy_claude"]["state"], "excluded-client(agy)")
        self.assertEqual(res["pick"]["pool"], "codex")

    def test_config_spelling_cannot_bypass_exclusions(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = route.load_pool_config(pool_file(d, pools=[
                {"id": " Claude ", "client": "Claude ", "family": "Claude ", "roles": [" Guard "]},
                {"id": "agy_claude", "family": "\tCLAUDE\n"},
                {"id": "codex", "client": " Codex", "family": "OpenAI "},
            ]))
        metas = {p["id"]: p for p in cfg["pools"]}
        self.assertEqual((metas["claude"]["client"], metas["claude"]["family"], metas["claude"]["roles"]),
                         ("claude", "claude", ["guard"]))
        self.assertEqual(metas["agy_claude"]["family"], "claude")
        self.assertEqual((metas["codex"]["client"], metas["codex"]["family"]), ("codex", "openai"))

        payload = sample_payload(claude_7d="80%")
        self.assertEqual(route.route(payload, "guard", pool_config=cfg, now=self.NOW)["pick"]["pool"],
                         "claude")
        res = route.route(payload, "guard", exclude_family="claude", pool_config=cfg, now=self.NOW)
        for name in ("claude", "agy_claude"):
            self.assertEqual(by_pool(res)[name]["state"], "excluded-family(claude)")
        self.assertEqual(res["pick"]["pool"], "codex")

        res = route.route(payload, "guard", exclude_family="claude", exclude_client="codex",
                          pool_config=cfg, now=self.NOW)
        self.assertEqual(by_pool(res)["codex"]["state"], "excluded-client(codex)")
        self.assertIsNone(res["pick"])


class UnmeteredFallbackTests(unittest.TestCase):
    """(c) devin has no live reading: last resort only, never a 1000-point winner."""
    NOW = RouteTests.NOW

    def test_devin_disabled_by_default_even_when_everything_else_is_out(self):
        res = route.route(sample_payload(), "guard", now=self.NOW)
        self.assertEqual(by_pool(res)["devin"]["state"], "disabled")
        self.assertNotEqual(res["pick"]["pool"], "devin")

        dry = route.route(sample_payload(codex_7d="3%", agy_c7="4%"), "worker", now=self.NOW)
        self.assertEqual(dry["queen_health"]["status"], "ok")
        self.assertEqual(by_pool(dry)["devin"]["state"], "disabled")
        self.assertIsNone(dry["pick"])

    def test_healthy_metered_pool_beats_allowed_devin_for_every_role(self):
        for role in route.ROLES:
            res = route.route(sample_payload(), role, allowed="codex,devin", now=self.NOW)
            self.assertEqual(res["pick"]["pool"], "codex", role)
            devin = by_pool(res)["devin"]
            self.assertEqual((devin["score"], devin["state"]), (0.5, "unmetered-fallback"))
            self.assertIsNone(devin["r5h"])
            self.assertIsNone(devin["r7d"])

    def test_low_scoring_metered_pool_still_outranks_devin(self):
        res = route.route(sample_payload(agy_c5="无数据", agy_c7="70.49%"), "worker",
                          allowed="agy_claude,devin", now=self.NOW)
        self.assertLess(by_pool(res)["agy_claude"]["score"], by_pool(res)["devin"]["score"])
        self.assertEqual(res["pick"]["pool"], "agy_claude")
        self.assertEqual([r["pool"] for r in res["ranked"]], ["agy_claude", "devin"])

    def test_devin_takes_over_when_all_metered_pools_cool_down(self):
        res = route.route(sample_payload(codex_7d="3%"), "worker", allowed="claude,codex,devin",
                          now=self.NOW)
        self.assertEqual(res["pick"]["pool"], "devin")
        self.assertEqual(res["pick"]["state"], "unmetered-fallback")

    def test_devin_enabled_in_config_is_fallback_without_allowed(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = route.load_pool_config(pool_file(d, pools=[
                {"id": "codex"}, {"id": "devin", "enabled": True}]))
        self.assertEqual(route.route(sample_payload(), "worker", pool_config=cfg, now=self.NOW)
                         ["pick"]["pool"], "codex")
        self.assertEqual(route.route(sample_payload(codex_5h="1%"), "worker", pool_config=cfg,
                                     now=self.NOW)["pick"]["pool"], "devin")


class PoolConfigTests(unittest.TestCase):
    """Shared model-pool.json contract and (d) output fields."""
    NOW = RouteTests.NOW

    def test_builtin_defaults_and_output_fields(self):
        res = route.route(sample_payload(), "worker", now=self.NOW)
        self.assertEqual(res["pool_config"], "builtin")
        self.assertEqual(res["floors"], {"r5h": 5.0, "r7d": 5.0})
        self.assertEqual([r["pool"] for r in res["ranked"]][0], "codex")
        self.assertEqual({r["pool"] for r in res["ranked"]},
                         {"claude", "codex", "agy_gemini", "agy_claude", "devin"})
        for item in res["ranked"] + [res["pick"]]:
            for key in ("model", "family", "enabled", "roles", "url"):
                self.assertIn(key, item)
        self.assertEqual(res["pick"]["model"], "gpt-6.2-astra")
        self.assertEqual(res["pick"]["family"], "openai")
        self.assertIs(by_pool(res)["devin"]["enabled"], False)
        self.assertEqual(by_pool(res)["agy_gemini"]["state"], "role-not-allowed(worker)")
        self.assertEqual(by_pool(res)["agy_gemini"]["roles"], ["guard", "scout"])

    def test_path_resolution_order(self):
        home_default = Path.home() / ".config" / "swarm-hive" / "model-pool.json"
        self.assertEqual(route.pool_config_path(None, {}), home_default)
        self.assertEqual(route.pool_config_path(None, {"XDG_CONFIG_HOME": "/x"}),
                         Path("/x/swarm-hive/model-pool.json"))
        env = {"XDG_CONFIG_HOME": "/x", "MUSEHIVE_MODEL_POOL": "/env/pool.json"}
        self.assertEqual(route.pool_config_path(None, env), Path("/env/pool.json"))
        self.assertEqual(route.pool_config_path("/cli/pool.json", env), Path("/cli/pool.json"))

    def test_only_a_missing_default_file_falls_back_to_builtin(self):
        with tempfile.TemporaryDirectory() as d:
            env = {"XDG_CONFIG_HOME": d}
            self.assertEqual(route.load_pool_config(None, env), route.builtin_pool_config())
            self.assertEqual(route.load_pool_config(None, dict(env, MUSEHIVE_MODEL_POOL="")),
                             route.builtin_pool_config())

    def test_explicit_missing_path_raises_instead_of_falling_back(self):
        with tempfile.TemporaryDirectory() as d:
            pool_file(Path(d) / "swarm-hive")  # a valid default file must not rescue a mistyped path
            env = {"XDG_CONFIG_HOME": d}
            absent = str(Path(d) / "absent.json")
            cases = {"--pool-config": (absent, env),
                     "$MUSEHIVE_MODEL_POOL": (None, dict(env, MUSEHIVE_MODEL_POOL=absent)),
                     "--pool-config ": (d, env),   # a directory is not a config file
                     "--pool-config  ": ("", env)}  # an empty flag value is still an explicit path
            for named_by, (cli_path, case_env) in cases.items():
                with self.subTest(named_by=named_by, cli_path=cli_path):
                    with self.assertRaises(route.PoolConfigError) as ctx:
                        route.load_pool_config(cli_path, case_env)
                    self.assertIn(named_by.strip(), str(ctx.exception))
                    self.assertIn("does not exist", str(ctx.exception))

    def test_config_found_through_env_and_xdg(self):
        with tempfile.TemporaryDirectory() as d:
            xdg = pool_file(Path(d) / "swarm-hive", floors={"r5h": 11})
            env_file = pool_file(d, floors={"r5h": 22}, name="env.json")
            cli_file = pool_file(d, floors={"r5h": 33}, name="cli.json")
            env = {"XDG_CONFIG_HOME": d}
            self.assertEqual(route.load_pool_config(None, env)["source"], str(xdg))
            self.assertEqual(route.load_pool_config(None, env)["floors"], {"r5h": 11.0, "r7d": 5.0})
            env["MUSEHIVE_MODEL_POOL"] = str(env_file)
            self.assertEqual(route.load_pool_config(None, env)["floors"]["r5h"], 22.0)
            self.assertEqual(route.load_pool_config(str(cli_file), env)["floors"]["r5h"], 33.0)

    def test_config_binds_enabled_roles_floors_and_model(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = route.load_pool_config(pool_file(d, floors={"r5h": 10.0, "r7d": 10.0}, pools=[
                {"id": "claude", "label": "Claude", "vendor": "claude", "client": "claude",
                 "family": "claude", "model": "fable", "roles": ["worker", "guard", "scout"],
                 "enabled": True, "url": "https://claude.ai/settings/usage"},
                {"id": "codex", "label": "Codex", "vendor": "codex", "client": "codex",
                 "family": "openai", "model": "pinned-strong-model", "roles": ["guard"],
                 "enabled": True, "url": "https://chatgpt.com/codex/settings/usage"},
                {"id": "agy_claude", "label": "AGY", "vendor": "antigravity", "client": "agy",
                 "family": "claude", "model": "claude-opus-5-5-high", "roles": ["worker"],
                 "enabled": False, "url": "https://one.google.com"},
            ]))
        guard = route.route(sample_payload(), "guard", pool_config=cfg, now=self.NOW)
        self.assertEqual(guard["pick"]["pool"], "codex")
        self.assertEqual(guard["pick"]["model"], "pinned-strong-model")
        self.assertEqual(guard["floors"], {"r5h": 10.0, "r7d": 10.0})
        self.assertNotIn("agy_gemini", by_pool(guard))  # not listed -> not in the safe pool

        worker = route.route(sample_payload(), "worker", pool_config=cfg, now=self.NOW)
        self.assertEqual(by_pool(worker)["codex"]["state"], "role-not-allowed(worker)")
        self.assertEqual(by_pool(worker)["agy_claude"]["state"], "disabled")
        self.assertIsNone(worker["pick"])

        # explicit --allowed overrides enabled=false, but never roles
        forced = route.route(sample_payload(), "worker", allowed="agy_claude,codex",
                             pool_config=cfg, now=self.NOW)
        self.assertEqual(forced["pick"]["pool"], "agy_claude")
        self.assertIs(forced["pick"]["enabled"], False)
        self.assertEqual(by_pool(forced)["codex"]["state"], "role-not-allowed(worker)")

    def test_config_floors_change_cooldown(self):
        payload = sample_payload(codex_7d="9%")
        self.assertEqual(route.route(payload, "worker", allowed="codex", now=self.NOW)
                         ["pick"]["pool"], "codex")
        with tempfile.TemporaryDirectory() as d:
            cfg = route.load_pool_config(pool_file(d, floors={"r5h": 10.0, "r7d": 10.0}))
        res = route.route(payload, "worker", allowed="codex", pool_config=cfg, now=self.NOW)
        self.assertIn("cooldown", by_pool(res)["codex"]["state"])
        self.assertIsNone(res["pick"])

    def test_config_order_breaks_ties(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = route.load_pool_config(pool_file(d, pools=[
                {"id": "devin_b", "client": "devin"}, {"id": "devin_a", "client": "devin"}]))
        res = route.route(sample_payload(), "worker", pool_config=cfg, now=self.NOW)
        self.assertEqual(res["pick"]["pool"], "devin_b")

    def test_bad_config_raises_instead_of_falling_back(self):
        bad_bodies = {
            "truncated json": '{"version": 1, "pools": [',
            "wrong version": '{"version": 2}',
            "not an object": '[1, 2]',
            "pools not a list": '{"version": 1, "pools": {}}',
            "pool without id": '{"version": 1, "pools": [{"client": "codex"}]}',
            "duplicate id": '{"version": 1, "pools": [{"id": "codex"}, {"id": "CODEX"}]}',
            "string enabled": '{"version": 1, "pools": [{"id": "codex", "enabled": "false"}]}',
            "roles not a list": '{"version": 1, "pools": [{"id": "codex", "roles": "guard"}]}',
            "floor not a number": '{"version": 1, "floors": {"r5h": "10"}}',
            "floor is a bool": '{"version": 1, "floors": {"r5h": true}}',
            "floor is null": '{"version": 1, "floors": {"r7d": null}}',
            "floor negative": '{"version": 1, "floors": {"r5h": -1}}',
            "floor above 100": '{"version": 1, "floors": {"r7d": 100.5}}',
            "floor NaN": '{"version": 1, "floors": {"r5h": NaN}}',
            "floor Infinity": '{"version": 1, "floors": {"r7d": Infinity}}',
            "floor -Infinity": '{"version": 1, "floors": {"r5h": -Infinity}}',
            "floor overflows to inf": '{"version": 1, "floors": {"r5h": 1e999}}',
            "floor huge int": '{"version": 1, "floors": {"r5h": 1' + "0" * 400 + '}}',
            "id not a string": '{"version": 1, "pools": [{"id": 7}]}',
            "id blank": '{"version": 1, "pools": [{"id": "  "}]}',
            "duplicate id after strip": '{"version": 1, "pools": [{"id": "codex"}, {"id": " Codex "}]}',
            "family empty": '{"version": 1, "pools": [{"id": "codex", "family": ""}]}',
            "family blank": '{"version": 1, "pools": [{"id": "codex", "family": "  "}]}',
            "family not a string": '{"version": 1, "pools": [{"id": "codex", "family": 5}]}',
            "client null": '{"version": 1, "pools": [{"id": "codex", "client": null}]}',
            "client not a string": '{"version": 1, "pools": [{"id": "codex", "client": ["codex"]}]}',
            "role empty": '{"version": 1, "pools": [{"id": "codex", "roles": ["guard", ""]}]}',
            "role not a string": '{"version": 1, "pools": [{"id": "codex", "roles": [1]}]}',
        }
        with tempfile.TemporaryDirectory() as d:
            for label, body in bad_bodies.items():
                path = Path(d) / "model-pool.json"
                path.write_text(body, encoding="utf-8")
                with self.subTest(label), self.assertRaises(route.PoolConfigError) as ctx:
                    route.load_pool_config(str(path))
                self.assertIn(str(path), str(ctx.exception))

    def test_floor_bounds_are_inclusive(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = route.load_pool_config(pool_file(d, floors={"r5h": 0, "r7d": 100}))
        self.assertEqual(cfg["floors"], {"r5h": 0.0, "r7d": 100.0})


class CliTests(unittest.TestCase):
    def run_cli(self, directory, payload, *args, env=None):
        """Run route.py with a config home that holds no model-pool.json unless a test puts one."""
        quota = Path(directory) / "q.json"
        quota.write_text(json.dumps(payload), encoding="utf-8")
        full_env = {k: v for k, v in os.environ.items() if k != "MUSEHIVE_MODEL_POOL"}
        full_env["XDG_CONFIG_HOME"] = str(Path(directory) / "xdg")
        full_env.update(env or {})
        return subprocess.run([sys.executable, str(SCRIPTS / "route.py"), "--quota-json", str(quota), *args],
                              capture_output=True, text=True, env=full_env)

    def test_cli_exits_0_with_bound_model(self):
        with tempfile.TemporaryDirectory() as d:
            proc = self.run_cli(d, sample_payload(), "--role", "worker", "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            out = json.loads(proc.stdout)
            self.assertEqual(out["pick"]["pool"], "codex")
            self.assertEqual(out["pick"]["model"], "gpt-6.2-astra")
            self.assertIsNone(out["stop_reason"])

            text = self.run_cli(d, sample_payload(), "--role", "worker")
            self.assertEqual(text.returncode, 0, text.stderr)
            self.assertIn("pick=codex model=gpt-6.2-astra family=openai", text.stdout)

    def test_cli_exits_3_on_handoff_required(self):
        with tempfile.TemporaryDirectory() as d:
            proc = self.run_cli(d, sample_payload(agy_g5="10%"), "--role", "worker", "--json")
            self.assertEqual(proc.returncode, 3)
            out = json.loads(proc.stdout)
            self.assertEqual(out["queen_health"]["status"], "handoff_required")
            self.assertIsNone(out["pick"])

    def test_cli_exits_3_when_only_known_queen_window_is_at_limit(self):
        with tempfile.TemporaryDirectory() as d:
            proc = self.run_cli(d, sample_payload(agy_g5="n/a", agy_g7="1%"), "--role", "worker", "--json")
            self.assertEqual(proc.returncode, 3)
            out = json.loads(proc.stdout)
            self.assertEqual(out["queen_health"]["status"], "handoff_required")
            self.assertIsNone(out["queen_health"]["r5h"])
            self.assertEqual(out["queen_health"]["r7d"], 1.0)
            self.assertEqual(out["stop_reason"], "queen_handoff_required")

            text = self.run_cli(d, sample_payload(agy_g5="n/a", agy_g7="1%"), "--role", "worker")
            self.assertEqual(text.returncode, 3)
            self.assertIn("queen=handoff_required (agy_gemini 5h=n/a, 7d=1.0%)", text.stdout)

    def test_cli_exit_3_takes_precedence_over_exhausted_pool(self):
        with tempfile.TemporaryDirectory() as d:
            proc = self.run_cli(d, sample_payload(agy_g5="10%", codex_7d="3%"), "--role", "worker",
                                "--allowed", "claude,codex")
            self.assertEqual(proc.returncode, 3)

    def test_cli_exits_4_when_safe_pool_exhausted(self):
        with tempfile.TemporaryDirectory() as d:
            proc = self.run_cli(d, sample_payload(codex_7d="3%"), "--role", "worker",
                                "--allowed", "claude,codex", "--json")
            self.assertEqual(proc.returncode, 4)
            out = json.loads(proc.stdout)
            self.assertEqual(out["queen_health"]["status"], "ok")
            self.assertIsNone(out["pick"])
            self.assertEqual(out["stop_reason"], "safe_pool_exhausted")
            self.assertIn("safe model pool exhausted", proc.stderr)

    def test_cli_exits_4_when_exclude_family_leaves_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            proc = self.run_cli(d, sample_payload(claude_7d="80%", codex_7d="3%"),
                                "--role", "guard", "--exclude-family", "claude,gemini")
            self.assertEqual(proc.returncode, 4)
            self.assertIn("pick=NONE", proc.stdout)

    def test_cli_exclude_family_and_allowed_devin(self):
        with tempfile.TemporaryDirectory() as d:
            proc = self.run_cli(d, sample_payload(claude_7d="80%"), "--role", "guard",
                                "--exclude-family", "claude", "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(json.loads(proc.stdout)["pick"]["pool"], "codex")

            proc = self.run_cli(d, sample_payload(codex_7d="3%"), "--role", "worker",
                                "--allowed", "claude,codex,devin", "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(json.loads(proc.stdout)["pick"]["pool"], "devin")

    def test_cli_reads_config_from_flag_env_and_xdg(self):
        with tempfile.TemporaryDirectory() as d:
            only_claude = [{"id": "claude", "model": "from-xdg"}]
            pool_file(Path(d) / "xdg" / "swarm-hive", pools=only_claude)
            env_file = pool_file(d, pools=[{"id": "claude", "model": "from-env"}], name="env.json")
            cli_file = pool_file(d, pools=[{"id": "claude", "model": "from-cli"}], name="cli.json")
            payload = sample_payload(claude_7d="80%")

            def picked_model(*args, env=None):
                proc = self.run_cli(d, payload, "--json", *args, env=env)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                return json.loads(proc.stdout)["pick"]["model"]

            self.assertEqual(picked_model(), "from-xdg")
            env = {"MUSEHIVE_MODEL_POOL": str(env_file)}
            self.assertEqual(picked_model(env=env), "from-env")
            self.assertEqual(picked_model("--pool-config", str(cli_file), env=env), "from-cli")

    def test_cli_bad_config_fails_loudly(self):
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / "bad.json"
            bad.write_text("{not json", encoding="utf-8")
            for args, env in ((("--pool-config", str(bad)), None),
                              ((), {"MUSEHIVE_MODEL_POOL": str(bad)})):
                proc = self.run_cli(d, sample_payload(), "--json", *args, env=env)
                self.assertEqual(proc.returncode, 2)
                self.assertEqual(proc.stdout, "")
                self.assertIn("bad model pool config", proc.stderr)
                self.assertIn(str(bad), proc.stderr)

    def test_cli_exits_2_on_explicit_missing_config_path(self):
        with tempfile.TemporaryDirectory() as d:
            pool_file(Path(d) / "xdg" / "swarm-hive")  # valid default file must not mask the typo
            absent = str(Path(d) / "typo-pool.json")
            for args, env in ((("--pool-config", absent), None),
                              ((), {"MUSEHIVE_MODEL_POOL": absent})):
                with self.subTest(args=args, env=env):
                    proc = self.run_cli(d, sample_payload(), "--json", *args, env=env)
                    self.assertEqual(proc.returncode, 2)
                    self.assertEqual(proc.stdout, "")
                    self.assertIn("bad model pool config", proc.stderr)
                    self.assertIn(absent, proc.stderr)
                    self.assertIn("does not exist", proc.stderr)

    def test_cli_exits_2_on_out_of_range_floors(self):
        bodies = {"negative": '{"version": 1, "floors": {"r5h": -0.1}}',
                  "above 100": '{"version": 1, "floors": {"r7d": 101}}',
                  "NaN": '{"version": 1, "floors": {"r5h": NaN}}',
                  "Infinity": '{"version": 1, "floors": {"r7d": Infinity}}',
                  "bool": '{"version": 1, "floors": {"r5h": false}}'}
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "floors.json"
            for label, body in bodies.items():
                path.write_text(body, encoding="utf-8")
                with self.subTest(label):
                    proc = self.run_cli(d, sample_payload(), "--json", "--pool-config", str(path))
                    self.assertEqual(proc.returncode, 2)
                    self.assertEqual(proc.stdout, "")
                    self.assertIn("finite number from 0 to 100", proc.stderr)

    def test_cli_exclude_family_survives_config_spelling(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = pool_file(d, pools=[{"id": "claude", "family": "Claude "}, {"id": "codex"}],
                            name="spelled.json")
            payload = sample_payload(claude_7d="80%")
            proc = self.run_cli(d, payload, "--role", "guard", "--pool-config", str(cfg), "--json")
            self.assertEqual(json.loads(proc.stdout)["pick"]["pool"], "claude")

            proc = self.run_cli(d, payload, "--role", "guard", "--pool-config", str(cfg),
                                "--exclude-family", "claude", "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            out = json.loads(proc.stdout)
            self.assertEqual(out["pick"]["pool"], "codex")
            self.assertEqual(by_pool(out)["claude"]["state"], "excluded-family(claude)")

    def test_resolve_quota_script_env_cli_and_sibling(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            fake_repo = root / "muse-swarm"
            sibling_quota = root / "musehive" / "scripts" / "quota.py"
            sibling_quota.parent.mkdir(parents=True)
            sibling_quota.write_text("# stub\n", encoding="utf-8")

            # Auto-discovers sibling musehive/scripts/quota.py
            self.assertEqual(
                route.resolve_quota_script(env={}, repo_root=fake_repo, home=root / "empty_home"),
                sibling_quota,
            )

            # Env override wins; missing explicit env path fails closed
            env_quota = root / "custom_quota.py"
            env_quota.write_text("# stub\n", encoding="utf-8")
            self.assertEqual(
                route.resolve_quota_script(env={"MUSEHIVE_QUOTA_SCRIPT": str(env_quota)},
                                           repo_root=fake_repo, home=root / "empty_home"),
                env_quota,
            )
            with self.assertRaises(route.PoolConfigError):
                route.resolve_quota_script(env={"MUSEHIVE_QUOTA_SCRIPT": str(root / "missing.py")},
                                           repo_root=fake_repo, home=root / "empty_home")

            # CLI missing --quota-script exits 2 cleanly
            env = {k: v for k, v in os.environ.items() if k not in ("MUSEHIVE_MODEL_POOL", "MUSEHIVE_QUOTA_SCRIPT")}
            env["XDG_CONFIG_HOME"] = str(root / "xdg")
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS / "route.py"), "--quota-script", str(root / "nope.py")],
                capture_output=True, text=True, env=env,
            )
            self.assertEqual(proc.returncode, 2)
            self.assertIn("does not exist", proc.stderr)


if __name__ == "__main__":
    unittest.main()
