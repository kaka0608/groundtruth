"""Regenerate out/demo-scan.json and out/index.html from live calls.

The dashboard is committed, so it must be reproducible from a single command by
anyone with a key — a judge should not have to reverse-engineer which tokens
went into the demo.

Token selection is deliberate, not automated:

  BRK.Bx  the case the demo turns on — index silent, ledger live, six hazard
          extensions. Found by scanning trending/megafilter for hazard
          extensions rather than hard-coded, so if it ever delists the scan
          picks whatever replaced it.
  SI      the quieter case: both authorities revoked, transferFeeConfig still
          takes a cut. Proves "revoked" is not the same as "sellable".
  USDC    the boring control. A tool that flags USDC is worthless.
  BONK    a second clean control with a revoked authority.

    export COINGECKO_API_KEY=...
    python3 demo/build_dashboard.py
"""
from __future__ import annotations

import datetime
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from src.agent import audit_one          # noqa: E402
from src.coingecko import CoinGecko, ApiError  # noqa: E402
from src.solana_rpc import SolanaRpc, RpcError  # noqa: E402

# discovery lives in the demo driver; importing it here keeps one implementation
from demo.demo_audit import find_hazard_tokens as _find_hazard  # noqa: E402

CONTROLS = [
    ("EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", "USDC"),
    ("DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263", "BONK"),
]

# Hazard tokens are discovered live; these are the fallback if discovery finds
# nothing, which would itself be worth knowing about.
FALLBACK = [
    ("Xs6B6zawENwAbWVi7w92rjazLuAr5Az59qgWKcNb45x", "BRK.Bx"),
    ("DEW9dSN6QpWyNthphCpMmAbZP1Q4cEKR9xQXAri98WDP", "SI"),
]


def find_hazard_tokens(cg, rpc, limit=2):
    """Live hazard discovery, reusing the demo driver's implementation.

    De-duplicating this matters: the demo and the dashboard must agree on which
    tokens are interesting, or the video and the committed page drift apart.
    """
    rows = _find_hazard(cg, rpc, want=limit)
    if rows:
        return [(r["mint"], r["symbol"]) for r in rows]
    print("[build] live discovery found nothing; using the fallback pair",
          file=sys.stderr)
    return FALLBACK[:limit]


def main() -> int:
    cg = CoinGecko(api_key=os.environ.get("COINGECKO_API_KEY"))
    rpc = SolanaRpc(url=os.environ.get("SOLANA_RPC", "https://api.mainnet-beta.solana.com"))

    targets = find_hazard_tokens(cg, rpc) + CONTROLS
    reports = []
    for mint, sym in targets:
        try:
            rep = audit_one(cg, rpc, mint, symbol=sym)
        except (ApiError, RpcError) as e:
            print(f"[build] skip {sym}: {e}", file=sys.stderr)
            continue
        reports.append(rep)
        print(f"[build] {sym:8} {rep['verdict']:14} "
              f"critical={sum(1 for f in rep['findings'] if f['severity'] == 'critical')}",
              file=sys.stderr)

    if not reports:
        print("[build] nothing audited — refusing to write an empty dashboard",
              file=sys.stderr)
        return 1

    out = {
        "mode": "trending_pools+megafilter+controls",
        "scanned_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ"),
        "reports": reports,
    }
    os.makedirs(os.path.join(ROOT, "out"), exist_ok=True)
    with open(os.path.join(ROOT, "out/demo-scan.json"), "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=2)
    print(f"[build] wrote out/demo-scan.json ({len(reports)} reports)")

    from src.dashboard import main as dash_main  # noqa: PLC0415
    return dash_main([os.path.join(ROOT, "out/demo-scan.json"),
                      "-o", os.path.join(ROOT, "out/index.html")])


if __name__ == "__main__":
    sys.exit(main())
