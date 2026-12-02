#!/usr/bin/env bash
# demo.sh — the 3-minute story, as a runnable script.
#
# Written to be recorded, so it prints in beats with pauses a viewer can follow
# rather than dumping output. Every command in here is real; nothing is faked.
#
#   ./demo.sh          run it live
#   ./demo.sh --fast   no pauses (for piping / CI)

set -uo pipefail
cd "$(dirname "$0")"

FAST=0
[[ "${1:-}" == "--fast" ]] && FAST=1

C_RESET=$'\033[0m'; C_DIM=$'\033[2m'; C_B=$'\033[1m'
C_GRN=$'\033[32m'; C_RED=$'\033[31m'; C_YEL=$'\033[33m'; C_CYA=$'\033[36m'

pause() { (( FAST )) || sleep "${1:-1.6}"; }
beat()  { echo; echo "${C_CYA}▸ $*${C_RESET}"; pause 1.2; }
say()   { echo "${C_DIM}$*${C_RESET}"; pause 1.4; }
cmd()   { echo "${C_B}\$ $*${C_RESET}"; pause 0.7; }

clear 2>/dev/null || true

echo "${C_B}groundtruth${C_RESET} — on-chain verified Solana pool scout"
say "A screener tells you a token's liquidity."
say "groundtruth tells you whether that liquidity can be exited."
pause 2

beat "1. A screener ranks by liquidity. Here is what it misses."
say "CAHX: a token a liquidity-sorted list would show as tradeable."
cmd "python3 -m src.cli audit XsrstNGy7STAR22txNru2ahbEwdBadFJwYRCBNEQYBS --symbol CAHX"
python3 -m src.cli audit XsrstNGy7STAR22txNru2ahbEwdBadFJwYRCBNEQYBS --symbol CAHX 2>&1 | head -22
pause 3
echo
echo "${C_RED}The mint authority is still live.${C_RESET} The deployer can mint unlimited supply at any moment."
say "No amount of pool liquidity protects a holder from that."
pause 2.5

beat "2. But the same flag means the opposite on a real asset."
say "USDC also has a live mint authority — Circle's supply policy."
cmd "python3 -m src.cli audit EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
python3 -m src.cli audit EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v 2>&1 | head -12
pause 2.5
echo
echo "${C_GRN}Same on-chain fact. Different verdict.${C_RESET}"
say "The engine classifies the issuer from measured scale first, then interprets the authority —"
say "and it prints whether that class was measured or looked up."
pause 3

beat "3. That distinction is asserted by a test, not just claimed."
cmd "python3 -m unittest tests.test_risk.TestIssuerClassification -v"
python3 -m unittest tests.test_risk.TestIssuerClassification -v 2>&1 | tail -8
pause 2.5

beat "4. Full suite."
cmd "python3 -m unittest discover -s tests"
python3 -m unittest discover -s tests 2>&1 | tail -4
pause 2

beat "5. A scan across a mixed set — two clear, four blocked."
say "This set is the committed fixture: real on-chain snapshots of six tokens."
cmd "python3 -m src.cli brief out/demo-scan.json"
python3 -m src.cli brief out/demo-scan.json
pause 3

beat "6. Every report ends with what it does NOT know."
say "An audit that says 'no problems' while silently missing data is worse than no audit."
cmd "python3 -m src.cli audit So11111111111111111111111111111111111111112 2>/dev/null | tail -12"
python3 -m src.cli audit So11111111111111111111111111111111111111112 2>/dev/null | tail -12
pause 3

echo
echo "${C_B}Two evidence planes. Every number traceable to the call that produced it.${C_RESET}"
say "CoinGecko for what the market believes. Solana RPC for what the ledger enforces."
say "The finding that matters is where they disagree."
pause 2
echo
echo "${C_DIM}8 modules · stdlib only · 16 tests · memo, brief, JSON, dashboard${C_RESET}"
pause 2
