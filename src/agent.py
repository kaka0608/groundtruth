"""groundtruth.agent — an autonomous aggregator audit.

This is the part that makes groundtruth an agent rather than a command. It runs
on a schedule, decides what to look at without being told, compares the
aggregator's safety claim against the Solana ledger, remembers what it saw last
time, and reports only what changed.

Design rules, in order of importance:

1. **Never invent a number.** If a source is unreachable, the fact is unknown.
   Unknown is not zero and unknown is not safe. Every renderer receives a
   tri-state and renders the third state.

2. **Only report deltas.** A daily message that repeats yesterday's 40 findings
   is noise, and noise gets muted. The state file exists so the second run is
   silent about the things the first run already said.

3. **A new critical disagreement exits non-zero.** The job's exit code is the
   alarm. A cron job that always exits 0 has no way to wake anyone up, and a
   monitor that cannot fail is not a monitor.

4. **The brief goes out even when nothing changed**, but says so in one line.
   Silence is indistinguishable from a dead agent.

5. **No key, no pretending.** Without COINGECKO_API_KEY the onchain endpoints
   return 401. The agent reports that as a capability gap and degrades to the
   public-tier endpoints it can actually read, rather than fabricating claims.

Attribution: on-chain data is attributed per the Coingecko brand guide on every
outbound message. Verdict labels are ours and are disclosed as such.
"""
from __future__ import annotations

import datetime
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from .coingecko import ApiError, CoinGecko, SOLANA
from .crosscheck import (
    ATTRIBUTION_POWERED,
    ATTRIBUTION_TEXT,
    LABEL_DISCLOSURE,
    compare,
    extract_claim,
    extract_ledger,
    render_brief,
    render_memo,
    verdict_of,
    write_run,
)
from .scout import SEED
from .solana_rpc import RpcError, SolanaRpc

STATE_FILE = "agent-state.json"


# --------------------------------------------------------------------------
# delivery
# --------------------------------------------------------------------------

def send_telegram(text: str, token: str, chat_id: str, timeout: int = 20) -> dict:
    """Send the brief. Returns a result dict; never raises on a network error —
    a failed send must not destroy the run's findings."""
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    data = urllib.parse.urlencode({
        "chat_id": chat_id,
        "text": text[:4096],          # Telegram hard limit
        "parse_mode": "Markdown",
        "disable_web_page_preview": "true",
    }).encode()
    req = urllib.request.Request(url, data=data, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = json.loads(r.read())
            return {"ok": bool(body.get("ok")), "status": r.status}
    except urllib.error.HTTPError as e:
        detail = e.read()[:200].decode("utf-8", "replace")
        return {"ok": False, "status": e.code, "detail": detail}
    except (urllib.error.URLError, TimeoutError) as e:
        return {"ok": False, "status": 0, "detail": str(e)}


def send_webhook(text: str, url: str, timeout: int = 20) -> dict:
    """Generic sink (Discord, Slack, anything that takes JSON)."""
    body = json.dumps({"content": text[:1900], "text": text[:1900]}).encode()
    req = urllib.request.Request(
        url, data=body, method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return {"ok": 200 <= r.status < 300, "status": r.status}
    except urllib.error.HTTPError as e:
        return {"ok": False, "status": e.code}
    except (urllib.error.URLError, TimeoutError) as e:
        return {"ok": False, "status": 0, "detail": str(e)}


# --------------------------------------------------------------------------
# state
# --------------------------------------------------------------------------

def load_state(out_dir: str) -> dict:
    path = os.path.join(out_dir, STATE_FILE)
    if not os.path.exists(path):
        return {"seen": {}, "runs": 0}
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (json.JSONDecodeError, OSError):
        # A corrupt state file must not stop the agent; worst case it re-reports.
        return {"seen": {}, "runs": 0, "corrupt": True}


def save_state(out_dir: str, state: dict) -> str:
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, STATE_FILE)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2)
    return path


def _fingerprint(report: dict) -> str:
    """A stable signature for 'this token, with these findings'. Used to decide
    whether anything actually changed since the last run."""
    rules = sorted({f.get("rule", "") for f in (report.get("findings") or [])})
    return "|".join([report.get("mint", ""), report.get("verdict", "")] + rules)


# --------------------------------------------------------------------------
# discovery — the agent decides what to audit
# --------------------------------------------------------------------------

def discover(cg: CoinGecko, limit: int, mode: str) -> tuple[list[dict], str, list[str]]:
    """Return (candidates, mode_used, capability_gaps).

    Candidates are dicts with mint + symbol so the audit does not need a second
    lookup to label a finding. `capability_gaps` records what the agent could
    not do (missing key, endpoint 401) so the brief can say so out loud.
    """
    gaps: list[str] = []

    if mode == "seed":
        return ([{"mint": m, "symbol": s} for m, s in SEED[:limit]], "seed:forced", gaps)

    if mode in ("auto", "live"):
        try:
            payload = cg.new_pools(SOLANA)
            pools = payload.get("data") or []
            out = []
            for p in pools[:limit]:
                mint = _mint_from_pool(p)
                if not mint:
                    continue
                out.append({"mint": mint, "symbol": _symbol_from_pool(p)})
            if out:
                return out, "live:new_pools", gaps
            gaps.append("new_pools returned no parsable mints")
        except ApiError as e:
            gaps.append(f"new_pools failed: {e}")
            if mode == "live":
                return [], "live:failed", gaps

    # auto-mode fallback. Seed is labelled, never disguised as live discovery.
    return ([{"mint": m, "symbol": s} for m, s in SEED[:limit]], "seed:fallback", gaps)


def _mint_from_pool(pool: dict) -> str | None:
    """The response shape moved the mint to relationships.base_token.data.id and
    prefixed it with 'solana_'. attributes.base_token is null now. Handle both
    so a future re-shuffle does not silently produce zero candidates."""
    attrs = pool.get("attributes") or {}
    rel = (pool.get("relationships") or {}).get("base_token") or {}
    mint = ((rel.get("data") or {}) or {}).get("id")
    if mint:
        return mint.split("_", 1)[1] if mint.startswith("solana_") else mint
    base = attrs.get("base_token") or {}
    if isinstance(base, dict) and base.get("address"):
        return base["address"]
    return None


def _symbol_from_pool(pool: dict) -> str:
    attrs = pool.get("attributes") or {}
    sym = attrs.get("base_token_symbol") or (attrs.get("base_token") or {}).get("symbol")
    if sym:
        return sym
    name = attrs.get("name") or ""
    if "/" in name:
        return name.split("/")[0].strip()
    return ""


# --------------------------------------------------------------------------
# the audit itself
# --------------------------------------------------------------------------

def audit_one(cg: CoinGecko, rpc: SolanaRpc, mint: str, symbol: str) -> dict:
    """Read both planes for one token and return a report.

    Order matters: the claim is fetched first so that a total CoinGecko outage
    is distinguishable from a token with no data. If the claim cannot be read
    at all, the report says so instead of comparing against an empty dict.
    """
    gaps: list[str] = []

    # --- claim plane ------------------------------------------------------
    claim: dict = {"source": "coingecko:unavailable"}
    try:
        info = cg.token_info_full(SOLANA, mint)
        claim = extract_claim(info)
        if not claim.get("symbol"):
            claim["symbol"] = symbol
    except ApiError as e:
        if e.status == 401:
            gaps.append("no Analyst key — /tokens/info is closed to the public tier")
        else:
            gaps.append(f"claim read failed: {e}")

    # --- ledger plane -----------------------------------------------------
    ledger: dict = {"source": "solana:unavailable", "parsed": None}
    try:
        acct = rpc.mint_info(mint)
        chain = {
            "parsed": bool(acct.get("parsed")),
            "mint_authority": acct.get("mint_authority"),
            "freeze_authority": acct.get("freeze_authority"),
            "supply_ui": acct.get("supply_ui"),
            "decimals": acct.get("decimals"),
            "owner_program": acct.get("owner_program"),
            "extensions": acct.get("extensions"),
        }
        ledger = extract_ledger(chain)
    except (RpcError, AttributeError, TypeError) as e:
        gaps.append(f"ledger read failed: {e}")

    findings = compare(claim, ledger, mint, symbol or claim.get("symbol") or "")
    verdict, reason = verdict_of(findings, claim, ledger)

    # A capability gap is itself a finding about the audit, not about the token.
    for g in gaps:
        findings.append({
            "rule": "audit.capability_gap", "severity": "low",
            "headline": "Audit ran with reduced capability",
            "detail": g, "claim": claim.get("source"), "ledger": ledger.get("source"),
            "evidence": {"gap": g}, "owner": "groundtruth",
            "mint": mint, "symbol": symbol,
        })

    return {
        "mint": mint,
        "symbol": symbol or claim.get("symbol") or "",
        "verdict": verdict,
        "verdict_reason": reason,
        "claim": claim,
        "ledger": ledger,
        "findings": findings,
        "capability_gaps": gaps,
        "scanned_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }


# --------------------------------------------------------------------------
# main loop
# --------------------------------------------------------------------------

def run_once(out_dir: str = "out/agent", limit: int = 8, mode: str = "auto",
             notify: bool = True, verbose: bool = True) -> int:
    """One full cycle. Returns an exit code: 0 clean, 1 new critical found.

    A cron entry can call this directly:
        */360 * * * *  cd /path && python3 -m src.agent run
    """
    cg = CoinGecko()
    rpc = SolanaRpc()
    log = (lambda *a: print(*a, file=sys.stderr)) if verbose else (lambda *a: None)

    log(f"[agent] start · mode={mode} · key={'yes' if cg.api_key else 'NO'}")

    state = load_state(out_dir)
    seen: dict = state.get("seen") or {}

    cands, mode_used, gaps = discover(cg, limit, mode)
    log(f"[agent] {len(cands)} candidates · source={mode_used}")

    reports: list[dict] = []
    for i, c in enumerate(cands, 1):
        log(f"[agent] {i}/{len(cands)} {c['symbol'] or c['mint'][:8]}…")
        try:
            rep = audit_one(cg, rpc, c["mint"], c["symbol"])
        except (ApiError, RpcError) as e:
            log(f"[agent]   skip: {e}")
            continue
        reports.append(rep)
        time.sleep(0.4 if cg.api_key else 2.0)

    # --- what changed since last run --------------------------------------
    new_critical = []
    changed = []
    for rep in reports:
        fp = _fingerprint(rep)
        prior = seen.get(rep["mint"])
        rep["is_new"] = prior is None
        rep["changed"] = prior is not None and prior != fp
        if rep["is_new"] or rep["changed"]:
            changed.append(rep)
            if rep["verdict"] == "do not trade":
                new_critical.append(rep)
        seen[rep["mint"]] = fp

    run = write_run(out_dir, reports, mode_used)
    brief = run["brief"]

    # Tell the reader what is different, not what is true.
    if changed:
        header = f"*{len(changed)} change(s)* since last run\n"
    else:
        header = "_no change since last run_\n"
    if gaps:
        header += "".join(f"⚠️ {g}\n" for g in gaps[:4])
    outbound = header + "\n" + brief

    # --- deliver ----------------------------------------------------------
    delivery = {"attempted": False}
    if notify:
        token = os.environ.get("TG_TOKEN")
        chat = os.environ.get("TG_CHAT")
        hook = os.environ.get("AGENT_WEBHOOK")
        delivery["attempted"] = True
        if token and chat:
            delivery["telegram"] = send_telegram(outbound, token, chat)
            log(f"[agent] telegram -> {delivery['telegram']}")
        elif hook:
            delivery["webhook"] = send_webhook(outbound, hook)
            log(f"[agent] webhook -> {delivery['webhook']}")
        else:
            delivery["skipped"] = "no TG_TOKEN/TG_CHAT or AGENT_WEBHOOK set"
            log("[agent] no delivery sink configured — brief written to disk only")

    # memos for anything that is not clean
    memo_dir = os.path.join(out_dir, "memos")
    os.makedirs(memo_dir, exist_ok=True)
    for rep in reports:
        if rep["verdict"] in ("do not trade", "caution"):
            with open(os.path.join(memo_dir, f"{rep['symbol'] or rep['mint'][:8]}.md"),
                      "w", encoding="utf-8") as fh:
                fh.write(render_memo(rep))

    state["seen"] = seen
    state["runs"] = int(state.get("runs") or 0) + 1
    state["last_run"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    state["last_mode"] = mode_used
    state["delivery"] = delivery
    save_state(out_dir, state)

    log(f"[agent] done · {run['total']} audited · {run['blocked']} do-not-trade "
        f"· {len(changed)} changed")

    # The exit code is the alarm. Only a NEW critical disagreement trips it, so
    # a standing finding does not cry wolf every single run.
    return 1 if new_critical else 0


def run_forever(interval_s: int, out_dir: str, limit: int, mode: str) -> int:
    """Loop mode for environments without cron. Catches everything so one bad
    cycle cannot kill a long-running agent."""
    while True:
        try:
            run_once(out_dir=out_dir, limit=limit, mode=mode)
        except Exception as e:                      # noqa: BLE001 — a loop must not die
            print(f"[agent] cycle failed: {type(e).__name__}: {e}", file=sys.stderr)
        time.sleep(interval_s)
