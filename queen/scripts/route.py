"""Quota-aware swarm router & queen lifeline monitor.

Reads live quota from musehive's `scripts/quota.py --hive-json` (resolved via
`--quota-script`, `$MUSEHIVE_QUOTA_SCRIPT`, or sibling `musehive` checkouts;
or offline via `--quota-json`), binds it onto the ordered safe model pool
(shared model-pool.json, or the built-in public defaults when no config was
named and the default file is absent) and selects the best pool for a role
while protecting the AGY queen.

Exit codes: 0 picked | 2 bad pool config or missing quota script |
3 queen handoff required | 4 queen fine but the whole safe pool is exhausted
(stop, never downgrade).
"""
import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

QUOTA_SCRIPT_ENV = "MUSEHIVE_QUOTA_SCRIPT"
_REPO_ROOT = Path(__file__).resolve().parents[2]
PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")
RESET_RE = re.compile(r"(\d{2})-(\d{2})\s+(\d{2}):(\d{2})")

FLOOR_5H = 5.0
FLOOR_7D = 5.0
QUEEN_THROTTLE_5H = 20.0
QUEEN_HANDOFF_5H = 12.0
QUEEN_HANDOFF_7D = 8.0

ROLES = ("worker", "guard", "scout")
POOL_CONFIG_VERSION = 1
POOL_CONFIG_ENV = "MUSEHIVE_MODEL_POOL"
# Clients without a live quota reading: usable only as a last-resort fallback.
UNMETERED_CLIENTS = frozenset({"devin"})
UNMETERED_SCORE = 0.5
UNMETERED_STATE = "unmetered-fallback"

EXIT_OK = 0
EXIT_BAD_CONFIG = 2
EXIT_QUEEN_HANDOFF = 3
EXIT_POOL_EXHAUSTED = 4

# Built-in public defaults, in priority order (ties keep this order).
DEFAULT_POOLS = (
    {"id": "claude", "label": "Claude", "vendor": "claude", "client": "claude",
     "family": "claude", "model": "fable", "roles": ["worker", "guard", "scout"],
     "enabled": True, "url": "https://claude.ai/settings/usage"},
    {"id": "codex", "label": "Codex", "vendor": "codex", "client": "codex",
     "family": "openai", "model": "gpt-6.2-astra", "roles": ["worker", "guard", "scout"],
     "enabled": True, "url": "https://chatgpt.com/codex/settings/usage"},
    {"id": "agy_gemini", "label": "AGY · Gemini", "vendor": "antigravity", "client": "agy",
     "family": "gemini", "model": "gemini-4-neon-high", "roles": ["guard", "scout"],
     "enabled": True, "url": "https://one.google.com"},
    {"id": "agy_claude", "label": "AGY · Claude/GPT", "vendor": "antigravity", "client": "agy",
     "family": "claude", "model": "claude-opus-5-5-high", "roles": ["worker", "guard", "scout"],
     "enabled": True, "url": "https://one.google.com"},
    {"id": "devin", "label": "Devin", "vendor": "devin", "client": "devin",
     "family": "devin", "model": "default", "roles": ["worker", "guard", "scout"],
     "enabled": False, "url": "https://app.devin.ai/settings"},
)
_DEFAULT_BY_ID = {p["id"]: p for p in DEFAULT_POOLS}


class PoolConfigError(ValueError):
    """The model-pool config exists but cannot be used."""


def parse_pct(text):
    m = PCT_RE.search(str(text or ""))
    return float(m.group(1)) if m else None


def hours_until_reset(text, now):
    m = RESET_RE.search(str(text or ""))
    if not m:
        return 5.0
    mo, dy, hr, mn = (int(x) for x in m.groups())
    cand = now.replace(month=mo, day=dy, hour=hr, minute=mn, second=0, microsecond=0)
    if cand < now - timedelta(hours=12):
        try:
            cand = cand.replace(year=now.year + 1)
        except ValueError:
            pass
    diff_h = (cand - now).total_seconds() / 3600.0
    return max(diff_h, 0.25)


def _csv(text):
    return {a.strip().lower() for a in str(text or "").split(",") if a.strip()}


def _pct_text(value):
    return "n/a" if value is None else f"{value}%"


def _explicit_pool_config(cli_path, env):
    """(path, who named it) when the user named a config, else (None, None)."""
    if cli_path is not None:
        return str(cli_path), "--pool-config"
    if env.get(POOL_CONFIG_ENV):
        return env[POOL_CONFIG_ENV], f"${POOL_CONFIG_ENV}"
    return None, None


def _quota_script_candidates(repo_root=None, home=None):
    root = Path(repo_root) if repo_root is not None else _REPO_ROOT
    h = Path(home) if home is not None else Path.home()
    return [
        root.parent / "musehive" / "scripts" / "quota.py",
        root.parent / "musehive" / "musehive" / "scripts" / "quota.py",
        root.parent.parent / "musehive" / "scripts" / "quota.py",
        root.parent.parent / "musehive" / "musehive" / "scripts" / "quota.py",
        h / ".local" / "share" / "musehive" / "scripts" / "quota.py",
    ]


def resolve_quota_script(cli_path=None, env=None, repo_root=None, home=None):
    """Resolve musehive/scripts/quota.py: --quota-script > $MUSEHIVE_QUOTA_SCRIPT > sibling checkouts."""
    env = os.environ if env is None else env
    explicit = cli_path if cli_path is not None else env.get(QUOTA_SCRIPT_ENV)
    if explicit:
        who = "--quota-script" if cli_path is not None else f"${QUOTA_SCRIPT_ENV}"
        p = Path(str(explicit)).expanduser()
        if not p.is_file():
            raise PoolConfigError(f"quota script from {who} does not exist: {p}")
        return p
    for cand in _quota_script_candidates(repo_root=repo_root, home=home):
        if cand.is_file():
            return cand
    raise PoolConfigError(
        f"musehive quota.py not found; pass --quota-json, --quota-script, or set ${QUOTA_SCRIPT_ENV}"
    )


def pool_config_path(cli_path=None, env=None):
    """CLI --pool-config > $MUSEHIVE_MODEL_POOL > $XDG_CONFIG_HOME/swarm-hive/model-pool.json."""
    env = os.environ if env is None else env
    explicit, _ = _explicit_pool_config(cli_path, env)
    if explicit is not None:
        return Path(explicit).expanduser()
    base = env.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base).expanduser() / "swarm-hive" / "model-pool.json"


def builtin_pool_config():
    return {"version": POOL_CONFIG_VERSION, "source": "builtin",
            "floors": {"r5h": FLOOR_5H, "r7d": FLOOR_7D},
            "pools": [dict(p, roles=list(p["roles"])) for p in DEFAULT_POOLS]}


def _ident(value, what):
    """Matching keys (id, client, family, roles) compare stripped and lowercased,
    so 'Claude ' cannot slip past --exclude-family claude."""
    if not isinstance(value, str) or not value.strip():
        raise PoolConfigError(f"{what} must be a non-empty string")
    return value.strip().lower()


def _normalize_pool(raw, where):
    if not isinstance(raw, dict):
        raise PoolConfigError(f"{where}: each pool must be an object with a non-empty 'id'")
    pid = _ident(raw.get("id"), f"{where}: pool 'id'")
    base = _DEFAULT_BY_ID.get(pid, {})  # omitted fields fall back to the built-in pool of the same id

    def ident(key, fallback):
        if key in raw:
            return _ident(raw[key], f"{where}: pool '{pid}' {key}")
        return base.get(key, fallback)

    def text(key, fallback):
        return str(raw.get(key) or base.get(key) or fallback)

    client = ident("client", pid)
    roles = raw.get("roles", base.get("roles", list(ROLES)))
    if not isinstance(roles, list):
        raise PoolConfigError(f"{where}: pool '{pid}' roles must be a list of strings")
    roles = [_ident(r, f"{where}: pool '{pid}' roles entry") for r in roles]
    enabled = raw.get("enabled", base.get("enabled", True))
    if not isinstance(enabled, bool):
        raise PoolConfigError(f"{where}: pool '{pid}' enabled must be true or false")
    return {"id": pid, "label": text("label", pid), "vendor": text("vendor", client).strip().lower(),
            "client": client, "family": ident("family", client),
            "model": text("model", "default"), "roles": roles,
            "enabled": enabled, "url": text("url", "")}


def load_pool_config(cli_path=None, env=None):
    """Load the shared safe-model-pool config.

    Built-in defaults apply only when no config was named (no --pool-config, no
    $MUSEHIVE_MODEL_POOL) and the default file is absent. A named path that is
    missing, or any file that is unreadable, malformed or of an unknown shape,
    raises PoolConfigError: silently ignoring it could hide a mistyped path or
    re-enable pools the user switched off.
    """
    env = os.environ if env is None else env
    path = pool_config_path(cli_path, env)
    _, named_by = _explicit_pool_config(cli_path, env)
    if named_by:
        if not path.is_file():
            raise PoolConfigError(f"{path}: model pool config named by {named_by} does not exist")
    elif not os.path.lexists(path):
        return builtin_pool_config()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PoolConfigError(f"{path}: cannot read model pool config: {exc}") from exc
    if not isinstance(data, dict) or data.get("version") != POOL_CONFIG_VERSION:
        raise PoolConfigError(f"{path}: expected a JSON object with \"version\": {POOL_CONFIG_VERSION}")
    cfg = builtin_pool_config()
    cfg["source"] = str(path)
    floors = data.get("floors", {})
    if not isinstance(floors, dict):
        raise PoolConfigError(f"{path}: 'floors' must be an object")
    for key in ("r5h", "r7d"):
        if key in floors:
            val = floors[key]
            # The range test is False for NaN and fails for +-Infinity, so it also proves finiteness.
            if isinstance(val, bool) or not isinstance(val, (int, float)) or not 0 <= val <= 100:
                raise PoolConfigError(f"{path}: floors.{key} must be a finite number from 0 to 100")
            cfg["floors"][key] = float(val)
    if "pools" in data:
        if not isinstance(data["pools"], list):
            raise PoolConfigError(f"{path}: 'pools' must be a list")
        pools = [_normalize_pool(p, path) for p in data["pools"]]
        ids = [p["id"] for p in pools]
        if len(set(ids)) != len(ids):
            raise PoolConfigError(f"{path}: duplicate pool id in 'pools'")
        cfg["pools"] = pools
    return cfg


# Fallback when no pool matches exactly: model-name hints first, because one
# client can host several families (devin running a gemini model, agy running opus).
FAMILY_HINTS = (
    ("claude", ("claude", "fable", "opus", "sonnet", "haiku")),
    ("gemini", ("gemini",)),
    ("openai", ("gpt", "codex", "astra")),
    ("devin", ("swe-",)),
)
CLIENT_FAMILIES = {"claude": "claude", "codex": "openai", "gemini": "gemini", "devin": "devin"}


def resolve_family(client, model, pool_cfg=None):
    """Model family of a (client, model) pair: the one rule route.py and verdict.py share.

    Order: exact pool match on client-or-id plus model, model-name hints, pool id,
    a client that maps to one family in the pool, client-name hints.
    `pool_cfg` defaults to the live pool config (built-in pool if that is unusable).
    """
    client, model = (client or "").strip().lower(), (model or "").strip().lower()
    if pool_cfg is None:
        try:
            pool_cfg = load_pool_config()
        except PoolConfigError:
            pool_cfg = builtin_pool_config()
    pools = pool_cfg.get("pools", [])
    for p in pools:
        if client in (p["client"], p["id"]) and model == str(p["model"]).strip().lower():
            return p["family"]
    for family, hints in FAMILY_HINTS:
        if any(h in model for h in hints):
            return family
    by_id = {p["id"]: p["family"] for p in pools}
    if client in by_id:
        return by_id[client]
    families = {p["family"] for p in pools if p["client"] == client}
    if len(families) == 1:
        return families.pop()
    return CLIENT_FAMILIES.get(client) or client or model or "unknown"


def extract_pools(payload, now):
    """Live quota readings keyed by pool id; pools without a reading are absent."""
    pools = {}
    for sec in payload.get("sections") or []:
        heading = str(sec.get("heading") or "").lower()
        rows = sec.get("rows") or []
        if heading in ("claude", "codex"):
            r5 = r7 = None
            h5 = 5.0
            for row in rows:
                name = str(row[0]).lower()
                pct = parse_pct(row[1])
                if "5h" in name or "session" in name:
                    r5 = pct
                    h5 = hours_until_reset(row[2], now)
                elif "weekly" in name and "fable" not in name:
                    r7 = pct
            pools[heading] = {"r5h": r5, "r7d": r7, "h5": round(h5, 2)}
        elif heading == "antigravity":
            g5 = g7 = c5 = c7 = None
            gh5 = ch5 = 5.0
            for row in rows:
                name = str(row[0]).lower()
                pct = parse_pct(row[1])
                if "gemini" in name and "5h" in name:
                    g5, gh5 = pct, hours_until_reset(row[2], now)
                elif "gemini" in name and "7d" in name:
                    g7 = pct
                elif "claude" in name and "5h" in name:
                    c5, ch5 = pct, hours_until_reset(row[2], now)
                elif "claude" in name and "7d" in name:
                    c7 = pct
            pools["agy_gemini"] = {"r5h": g5, "r7d": g7, "h5": round(gh5, 2)}
            pools["agy_claude"] = {"r5h": c5, "r7d": c7, "h5": round(ch5, 2)}
    return pools


def score_pool(info, role=None, protect_agy=True, floors=None):
    """Return (score, state); score <= 0 means not selectable.

    One missing window falls back to the other (suffix -7d / -5h); only a pool
    with no reading at all is unknown, unless its client is unmetered.
    """
    floors = floors or {}
    f5, f7 = floors.get("r5h", FLOOR_5H), floors.get("r7d", FLOOR_7D)
    r5, r7, h5 = info.get("r5h"), info.get("r7d"), info.get("h5") or 5.0
    if r5 is None and r7 is None:
        if info.get("client") in UNMETERED_CLIENTS:
            return (UNMETERED_SCORE, UNMETERED_STATE)
        return (-1.0, "unknown-quota")
    if (r5 is not None and r5 <= f5) or (r7 is not None and r7 <= f7):
        shown = ",".join(f"{k}={_pct_text(v)}" for k, v in (("5h", r5), ("7d", r7)))
        return (-1.0, f"cooldown({shown})")
    if r5 is None:
        burn_pressure, suffix = r7 / 24.0, "-7d"
    elif r7 is None:
        burn_pressure, suffix = r5 / max(h5, 0.25), "-5h"
    else:
        burn_pressure, suffix = min(r5, r7) / max(h5, 0.25), ""
    state = "active"
    if info.get("client") == "agy" and protect_agy:
        burn_pressure *= 0.15  # heavily protect queen's AGY reserve
        state = "agy-protected"
    return (max(round(burn_pressure, 2), 0.01), state + suffix)


def queen_health(pools):
    """Lifeline first: one known window at its limit decides, even when the other is missing."""
    g = pools.get("agy_gemini", {})
    r5, r7 = g.get("r5h"), g.get("r7d")
    if (r5 is not None and r5 <= QUEEN_HANDOFF_5H) or (r7 is not None and r7 <= QUEEN_HANDOFF_7D):
        return {"status": "handoff_required", "r5h": r5, "r7d": r7,
                "action": "STOP dispatching; commit+push all progress and write queen handoff"}
    if r5 is not None and r5 <= QUEEN_THROTTLE_5H:
        return {"status": "throttle", "r5h": r5, "r7d": r7,
                "action": "delegate all heavy work to codex/claude/devin; conserve queen turns"}
    if r5 is None or r7 is None:
        return {"status": "unknown", "r5h": r5, "r7d": r7, "action": "proceed-with-caution"}
    return {"status": "ok", "r5h": r5, "r7d": r7, "action": "normal"}


def _rank_key(item):
    # Any healthy metered pool outranks the unmetered fallback, whatever its score.
    eligible = item["score"] > 0
    return (eligible, eligible and item["state"] != UNMETERED_STATE, item["score"])


def route(payload, role, allowed=None, now=None, exclude_family=None, exclude_client=None,
          pool_config=None):
    """Rank the safe pool for `role`. `pool_config` defaults to the built-in pool.

    Without `allowed`, only pools that are enabled and list `role` are selectable.
    An explicit `allowed` list overrides `enabled`, never roles or exclusions.
    """
    now = now or datetime.now()
    cfg = pool_config or builtin_pool_config()
    quota = extract_pools(payload, now)
    qh = queen_health(quota)
    allow_set, ex_family, ex_client = _csv(allowed), _csv(exclude_family), _csv(exclude_client)
    ranked = []
    for meta in cfg["pools"]:
        if allow_set and meta["client"] not in allow_set and meta["id"] not in allow_set:
            continue
        info = dict(quota.get(meta["id"], {}), client=meta["client"])
        if meta["family"] in ex_family:
            sc, state = -1.0, f"excluded-family({meta['family']})"
        elif meta["client"] in ex_client:
            sc, state = -1.0, f"excluded-client({meta['client']})"
        elif role not in meta["roles"]:
            sc, state = -1.0, f"role-not-allowed({role})"
        elif not allow_set and not meta["enabled"]:
            sc, state = -1.0, "disabled"
        else:
            sc, state = score_pool(info, role, floors=cfg["floors"])
        ranked.append({"pool": meta["id"], "client": meta["client"], "score": sc, "state": state,
                       "r5h": info.get("r5h"), "r7d": info.get("r7d"), "h5": info.get("h5"),
                       "model": meta["model"], "family": meta["family"],
                       "enabled": meta["enabled"], "roles": list(meta["roles"]),
                       "url": meta["url"]})
    ranked.sort(key=_rank_key, reverse=True)
    eligible = [r for r in ranked if r["score"] > 0]
    if qh["status"] == "handoff_required":
        pick, stop_reason = None, "queen_handoff_required"
    elif not eligible:
        pick, stop_reason = None, "safe_pool_exhausted"
    else:
        pick, stop_reason = eligible[0], None
    return {"observed_at": payload.get("observed_at"), "role": role,
            "queen_health": qh, "pick": pick, "stop_reason": stop_reason,
            "pool_config": cfg["source"], "floors": dict(cfg["floors"]), "ranked": ranked}


def exit_code(res):
    if res["queen_health"]["status"] == "handoff_required":
        return EXIT_QUEEN_HANDOFF
    return EXIT_OK if res["pick"] else EXIT_POOL_EXHAUSTED


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--role", choices=ROLES, default="worker")
    ap.add_argument("--allowed", default=None,
                    help="comma-separated clients or pool ids (e.g. claude,codex); overrides 'enabled'")
    ap.add_argument("--exclude-family", default=None,
                    help="comma-separated model families to exclude, e.g. the worker's family for a guard")
    ap.add_argument("--exclude-client", default=None, help="comma-separated clients to exclude")
    ap.add_argument("--pool-config", default=None,
                    help=f"model-pool.json path (else ${POOL_CONFIG_ENV}, else the XDG default); "
                         "a path named here or in the env var must exist")
    ap.add_argument("--quota-json", default=None, help="offline quota json file")
    ap.add_argument("--quota-script", default=None,
                    help=f"path to musehive/scripts/quota.py (else ${QUOTA_SCRIPT_ENV}, else sibling musehive)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    try:
        cfg = load_pool_config(args.pool_config)
    except PoolConfigError as exc:
        print(f"route.py: bad model pool config: {exc}", file=sys.stderr)
        return EXIT_BAD_CONFIG
    if args.quota_json:
        payload = json.loads(Path(args.quota_json).read_text(encoding="utf-8"))
    else:
        try:
            quota_script = resolve_quota_script(args.quota_script)
        except PoolConfigError as exc:
            print(f"route.py: {exc}", file=sys.stderr)
            return EXIT_BAD_CONFIG
        raw = subprocess.check_output([sys.executable, str(quota_script), "--hive-json"],
                                      text=True, timeout=30)
        payload = json.loads(raw)
    res = route(payload, args.role, args.allowed, exclude_family=args.exclude_family,
                exclude_client=args.exclude_client, pool_config=cfg)
    code = exit_code(res)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        p = res["pick"]
        qh = res["queen_health"]
        picked = f"{p['pool']} model={p['model']} family={p['family']} (score={p['score']})" if p else "NONE"
        print(f"role={args.role} pick={picked} | queen={qh['status']} "
              f"(agy_gemini 5h={_pct_text(qh['r5h'])}, 7d={_pct_text(qh['r7d'])})")
    if code == EXIT_POOL_EXHAUSTED:
        print("route.py: safe model pool exhausted - stop dispatching, do not downgrade; "
              "commit+push, write handoff, flag needs-boss", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
