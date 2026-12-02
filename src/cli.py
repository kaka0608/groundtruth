"""groundtruth — an audit of the aggregator.

CoinGecko publishes a claim about a Solana token; the ledger holds the fact.
This compares the two and reports the disagreement.

    python3 -m src.cli scan                # discover + audit, print brief
    python3 -m src.cli audit <mint>        # full memo for one token
    python3 -m src.cli agent --once        # one autonomous cycle, cron-ready
    python3 -m src.cli scan --json         # machine-readable
    python3 -m src.cli scan --mode seed    # force the offline seed set

Exit codes: 0 clean, 1 something critical found, 2 bad usage. That makes it
usable from cron and CI without parsing stdout.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from .coingecko import ApiError, CoinGecko
from .report import brief, memo
from .scout import audit_token, discover, SEED
from .solana_rpc import RpcError, SolanaRpc


def _save(out: str, name: str, text: str) -> str:
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, name)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


def cmd_scan(args) -> int:
    """Discover candidates, then audit each one through the claim-vs-ledger path.

    This used to call the legacy `scout.audit_token`, which only read the chain
    and so could say "clear" about a token whose index claim was missing or
    wrong. Two commands returning different verdicts for the same mint is a bug
    a reader will find in the first minute, so both `scan` and `audit` now go
    through `agent.audit_one`, and the verdict vocabulary is shared.
    """
    cg = CoinGecko(api_key=args.key)
    rpc = SolanaRpc(url=args.rpc)

    if args.mode == "seed":
        from .scout import Candidate
        cands = [Candidate(mint=m, symbol=s, source="seed:forced") for m, s in SEED[:args.limit]]
        mode = "seed:forced"
    else:
        cands, mode = discover(cg, limit=args.limit)

    print(f"[scan] {len(cands)} candidates, source={mode}", file=sys.stderr)

    from .agent import audit_one

    reps = []
    for i, c in enumerate(cands, 1):
        print(f"[scan] {i}/{len(cands)} {c.symbol or c.mint[:8]}…", file=sys.stderr)
        try:
            rep = audit_one(cg, rpc, c.mint, symbol=c.symbol)
        except (ApiError, RpcError) as e:
            print(f"[scan]   skip {c.mint[:8]}: {e}", file=sys.stderr)
            continue
        rep["candidate_source"] = c.source
        reps.append(rep)

    if args.json:
        print(json.dumps({"mode": mode, "reports": reps}, indent=2))
    else:
        print(brief(reps, mode))

    if args.out:
        _save(args.out, "scan.json", json.dumps({"mode": mode, "reports": reps}, indent=2))
        _save(args.out, "brief.md", brief(reps, mode))
        for r in reps:
            tag = (r.get("symbol") or r["mint"][:8]).replace("/", "_")
            _save(args.out, f"memo-{tag}.md", memo(r))
        print(f"[scan] wrote {len(reps)+2} files to {args.out}/", file=sys.stderr)

    return 1 if any(r.get("blocked") for r in reps) else 0


def cmd_audit(args) -> int:
    """Single-token audit — the aggregator comparison, not the legacy checker.

    This used to call the old risk engine, which only read the chain and knew
    nothing about the claim plane. That made `audit` disagree with `agent` about
    the same token, which is exactly the kind of inconsistency that makes a demo
    look fake. Both paths now run agent.audit_one, so there is one definition of
    what a verdict is.
    """
    from .agent import audit_one
    from .crosscheck import render_memo

    cg = CoinGecko(api_key=args.key)
    rpc = SolanaRpc(url=args.rpc)
    try:
        rep = audit_one(cg, rpc, args.mint, symbol=args.symbol or "")
    except (ApiError, RpcError) as e:
        print(f"[audit] failed: {e}", file=sys.stderr)
        return 2

    text = json.dumps(rep, indent=2) if args.json else render_memo(rep)
    print(text)
    if args.out:
        tag = (rep.get("symbol") or args.mint[:8]).replace("/", "_")
        ext = "json" if args.json else "md"
        print(f"[audit] wrote {_save(args.out, f'memo-{tag}.{ext}', text)}", file=sys.stderr)
    return 1 if rep.get("verdict") == "do not trade" else 0


def cmd_brief(args) -> int:
    """Render a brief from a saved scan. Lets the demo and the report path use
    the same mixed fixture instead of depending on live discovery."""
    from .report import brief as render_brief
    with open(args.scan_json, encoding="utf-8") as fh:
        scan = json.load(fh)
    print(render_brief(scan.get("reports") or [], scan.get("mode", "saved")))
    return 0


def cmd_agent(args) -> int:
    """Autonomous mode. See src/agent.py for the design rules."""
    from .agent import run_forever, run_once

    if args.loop:
        return run_forever(args.interval, args.out, args.limit, args.mode)
    if not args.once:
        print("[agent] neither --once nor --loop given; defaulting to --once",
              file=sys.stderr)
    return run_once(out_dir=args.out, limit=args.limit, mode=args.mode,
                    notify=not args.no_notify)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="groundtruth", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--key", default=None, help="CoinGecko API key (or $COINGECKO_API_KEY)")
    p.add_argument("--rpc", default=os.environ.get("SOLANA_RPC", "https://api.mainnet-beta.solana.com"))
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scan", help="discover pools and audit them")
    s.add_argument("--limit", type=int, default=8)
    s.add_argument("--mode", choices=["auto", "seed"], default="auto")
    s.add_argument("--json", action="store_true")
    s.add_argument("--out", default="out")
    s.set_defaults(fn=cmd_scan)

    a = sub.add_parser("audit", help="full memo for one mint")
    a.add_argument("mint")
    a.add_argument("--symbol", default=None, help="label when the price feed is unavailable")
    a.add_argument("--json", action="store_true")
    a.add_argument("--out", default=None)
    a.set_defaults(fn=cmd_audit)

    b = sub.add_parser("brief", help="render a brief from a saved scan JSON")
    b.add_argument("scan_json")
    b.set_defaults(fn=cmd_brief)

    ag = sub.add_parser("agent", help="run the autonomous audit loop (compare claim vs ledger)")
    ag.add_argument("--once", action="store_true",
                    help="run a single cycle and exit (for cron)")
    ag.add_argument("--loop", action="store_true",
                    help="run forever with --interval (for hosts without cron)")
    ag.add_argument("--interval", type=int, default=3600, help="seconds between cycles in --loop")
    ag.add_argument("--limit", type=int, default=8)
    ag.add_argument("--mode", choices=["auto", "live", "seed"], default="auto")
    ag.add_argument("--out", default="out/agent")
    ag.add_argument("--no-notify", action="store_true", help="skip Telegram/webhook delivery")
    ag.set_defaults(fn=cmd_agent)

    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
