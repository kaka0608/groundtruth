# groundtruth

**On-chain verified Solana pool scout.** A screener tells you a token's liquidity.
groundtruth tells you whether that liquidity can be exited — by reading the mint
account on Solana itself and comparing what the ledger enforces against what the
market is pricing.

Built for the [Long Tail: AI Agents with Coingecko Data](https://superteam.fun/earn/listing/long-tail-ai-agents-with-coingecko-data)
hackathon, AI Agents track.

![dashboard](screenshots/dashboard.png)

<p align="center">
  <img src="screenshots/cli-dangerous.png" width="47%" alt="a token with a live mint authority">
  <img src="screenshots/cli-usdc.png" width="47%" alt="the same flag on a governed issuer">
</p>
<p align="center"><em>Same on-chain fact, opposite verdicts — the difference is measured issuer scale.</em></p>

---

## The problem this solves

Solana memecoin screeners rank by liquidity, volume and holder count. All three
are *market* signals, and all three can be true while the token is unexitable:

| what the screener shows | what the chain says |
|---|---|
| `$84,000 liquidity` ✅ | `mintAuthority = 7pt9tkct…` 🔴 |
| `$12,400 liquidity` ✅ | `freezeAuthority = JDq14BWv…` 🔴 |
| `price $0.0043, 24h +38%` ✅ | supply is 7 tokens across 11 holders 🔴 |

None of those tokens is a rug *yet*. All of them can become one at the moment the
deployer signs a transaction. A liquidity-ranked screener will surface every one
of them as an opportunity.

**The finding that no single-source screener can produce is the disagreement.**
groundtruth reads both planes and prints where they contradict each other. On a
live demo run against Solana mainnet it blocked 4 of 6 tokens that a
liquidity-sorted list would have ranked as tradeable.

---

## The design decision that matters

`mintAuthority != null` is the **same on-chain fact** on USDC and on a
three-hour-old memecoin. The meaning is opposite:

- on USDC it is Circle's supply policy — a governed issuer's control
- on a thin new token it is a switch that dilutes holders to zero

A checker that flags both as critical is useless: it says "do not trade" about
USDC. A checker that flags neither is dangerous. So the engine **classifies the
issuer first**, from measured scale — supply, pool depth, holder count — and only
then interprets the authority:

| issuer class | live mint authority | live freeze authority |
|---|---|---|
| `established` (deep, widely held) | INFO — issuer policy | LOW — compliance control |
| `emerging` (thin, few holders) | **CRITICAL — do not trade** | **HIGH — honeypot shape** |
| `unknown` (no scale data) | CRITICAL, and the report says the class is unknown | HIGH |

When both data planes are rate-limited the classification falls back to a small
curated registry (`src/known_assets.py`), and every report **labels which source
it used** — `measured` or `registry — assertion, not measurement`. A registry hit
is never presented as a measurement.

This is asserted by tests, not just claimed:
`test_same_flag_two_verdicts` feeds an identical `mint_authority` value into two
tokens that differ only in scale and asserts opposite verdicts.

---

## How it works

```
                    ┌──────────────────────────┐
   candidate mints  │ discovery                 │  CoinGecko new_pools
        │           │ (degrades to seed list)   │  or curated fallback
        ▼           └──────────────────────────┘
   ┌─────────────────────────────────────────────┐
   │ audit                                       │
   │                                             │
   │  MARKET PLANE          CHAIN PLANE          │
   │  CoinGecko             Solana RPC           │
   │  ├ price               ├ getAccountInfo     │
   │  ├ DEX liquidity       │   mintAuthority    │
   │  └ pool reserve        │   freezeAuthority  │
   │                        ├ getTokenLargest…   │
   │                        └ supply             │
   │                                             │
   │         ▼ compare planes ▼                  │
   │  issuer classification → rules → findings   │
   └─────────────────────────────────────────────┘
        │
        ▼
   memo.md · brief (telegram) · scan.json · dashboard.html
```

Every finding carries `rule`, `severity`, `source`, the raw `evidence` values,
and where possible a `reproduce` command. Findings are sorted by severity, never
by execution order.

---

## Run it

No dependencies. Python 3.10+ standard library only.

```bash
git clone <repo> && cd groundtruth

# audit one token — full memo
python3 -m src.cli audit EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v

# a token with a live mint authority
python3 -m src.cli audit XsrstNGy7STAR22txNru2ahbEwdBadFJwYRCBNEQYBS

# scan: discover candidates and audit each
python3 -m src.cli scan --limit 8 --out out

# offline / rate-limited demo — curated seed set, labelled as such
python3 -m src.cli scan --mode seed --out out

# build the dashboard
python3 -m src.dashboard out/scan.json -o out/index.html

# tests
python3 -m unittest discover -s tests -v
```

Exit codes make it cron-usable: `0` clean, `1` a **new** critical disagreement
found, `2` bad usage.

## The agent

`scan` is a one-shot command. `agent` is the autonomous mode: it decides what
to look at, audits it, remembers what it saw, and reports only what changed.

```bash
# one cycle — drop this straight into cron
python3 -m src.cli agent --once --limit 8 --out out/agent

# hosts without cron: run forever, one cycle per hour
python3 -m src.cli agent --loop --interval 3600
```

```cron
# every 6 hours. exit 1 = a NEW critical disagreement, which is how the job
# itself becomes the alarm. A standing finding does not re-fire, so this does
# not cry wolf every run.
0 */6 * * * cd /path/to/groundtruth && /usr/bin/python3 -m src.cli agent --once >> /tmp/gt-agent.log 2>&1
```

What makes it an agent rather than a command:

- **It picks the targets.** `new_pools` on Solana by default; `--mode seed`
  forces the curated set. A fallback to seed is always labelled `seed:fallback`
  in the output — never disguised as live discovery.
- **It keeps state.** `out/agent/agent-state.json` holds a fingerprint per
  mint. The next run diffs against it, so yesterday's findings do not get
  repeated as if they were new.
- **It reports deltas.** The brief opens with `N change(s)` or `no change`.
- **It delivers.** Set `TG_TOKEN` + `TG_CHAT` for Telegram, or `AGENT_WEBHOOK`
  for anything that accepts JSON. With neither set it writes to disk and says
  so — it never pretends to have sent something.
- **It fails loudly.** A new critical disagreement exits `1`. A monitor that
  cannot fail is not a monitor.

### The rule the agent is built around

**A missing plane is not agreement.** If `/tokens/{addr}/info` returns 401 or
the RPC is down, the comparison did not happen and the verdict is
`inconclusive` — not `consistent`. An earlier version of this code returned
"index and ledger agree" when the claim was empty, which converts an outage
into a clean bill of health. `tests/test_crosscheck.py` pins that shut:

```python
def test_missing_claim_never_reports_consistent(self):
    ledger = ledger_parsed(mint_auth="SomeLiveAuthorityKey")
    findings = compare(CLAIM_DOWN, ledger, "mint1", "SYN")
    verdict, _ = verdict_of(findings, CLAIM_DOWN, ledger)
    self.assertNotEqual(verdict, "consistent")
```

Without `COINGECKO_API_KEY` every token comes back `inconclusive`, and the
brief says why. That is the correct behaviour — not a bug to work around.

### Environment

```bash
cp .env.example .env
# Analyst tier: 500k calls, 500 RPM. Required for /tokens/{addr}/info —
# without it the claim plane returns 401 and every audit is inconclusive.
export COINGECKO_API_KEY=...
# delivery (optional; without these the brief stays on disk)
export TG_TOKEN=...   TG_CHAT=...
# or: export AGENT_WEBHOOK=https://discord.com/api/webhooks/...
```

---

## How Coingecko API is used

CoinGecko is the **market plane** — it answers "what does the market believe this
token is worth, and how deep is the pool". It is a core dependency, not a
decoration: without it there is no liquidity figure to disagree with.

| endpoint | what it provides | where in code |
|---|---|---|
| `GET /onchain/networks/solana/tokens/{address}` | name, symbol, price, FDV, `total_reserve_in_usd` | `coingecko.token_info()` → `scout.market_snapshot()` |
| `GET /onchain/networks/solana/tokens/{address}/pools` | per-pool reserve, used when the token endpoint has no reserve | `coingecko.token_pools()` |
| `GET /onchain/simple/networks/solana/token_price/{addresses}` | DEX-derived price, no CEX listing required | `coingecko.onchain_token_price()` |
| `GET /onchain/networks/solana/new_pools` | candidate discovery (Analyst tier) | `coingecko.new_pools()` → `scout.discover()` |
| `GET /onchain/pools/megafilter` | server-side pre-filter to keep the audit list small (Analyst tier) | `coingecko.megafilter()` |
| `GET /onchain/networks/solana/trending_pools` | secondary discovery signal | `coingecko.trending_pools()` |

**Attribution.** Every rendered figure names its plane inline — `(CoinGecko)` on
price and liquidity, `(Solana RPC)` on supply and authorities — and the memo's
Sources block repeats the exact endpoint. The dashboard prints the source tag
beside each fact. This follows CoinGecko's attribution guide.

**Rate-limit honesty.** The public tier is aggressive. When CoinGecko returns 429
the liquidity field is recorded as `None` and rendered as **"unknown"**, never as
zero — a data outage and an empty pool are different facts and the engine treats
them differently (`liquidity.unavailable` is LOW; `liquidity.none` is HIGH). A
test asserts this distinction.

---

## How Solana is used

Solana is not a logo on the page. It is the **chain plane**, the half of the audit
that no aggregator can supply, read over JSON-RPC against
`https://api.mainnet-beta.solana.com`:

| RPC method | what it provides | why it decides the verdict |
|---|---|---|
| `getAccountInfo` (`jsonParsed`) | `mintAuthority`, `freezeAuthority`, `supply`, `decimals`, owner program | the deployer's live ability to mint or freeze is the rug mechanism itself |
| `getTokenLargestAccounts` | top holder balances | concentration: one account holding most supply is the whole exit market |
| `getTokenSupply` | cross-check on supply | reconcile against the mint account before dividing |

Findings that exist only because we read the chain:

- `mint.authority_live` — supply can be inflated at will
- `mint.freeze_live` — holder accounts can be frozen (honeypot switch)
- `holders.concentration` — a single account holds N% of supply
- `plane.mint_vs_liquidity` — **the cross-plane finding**: the market prices a
  token as tradeable while the deployer can still mint. Both statements are true
  simultaneously and the second decides the outcome.
- `plane.supply_mismatch` — reported FDV disagrees with price × on-chain supply

Token-2022 mints are detected by owner program (`TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb`)
and, when unparsed, reported as a disclosure gap rather than assumed safe.

---

## What the audit deliberately does not know

An audit that reports "no problems found" while silently missing data is worse
than no audit. Every report ends with an explicit **disclosure gaps** section.
Real examples from the demo run:

- `Holder distribution unavailable`
- `No pool liquidity reported by CoinGecko`
- `Token-2022 mint — extensions (fees, hooks, delegates) not inspected`

And one anomaly worth naming: WSOL reports **supply 0** on-chain while trading at
$72. That is correct — wrapped native supply is minted on wrap and burned on
unwrap, so the mint sits at zero at rest. The engine explains it
(`supply.zero_with_market`, INFO) instead of dividing by zero and printing an
infinite FDV, which is what a naive screener does.

---

## Verification

```
$ python3 -m unittest discover -s tests -v
Ran 16 tests in 0.002s
OK
```

Real run against Solana mainnet (2026-12-02, no API key, public tier):

| token | on-chain fact | verdict |
|---|---|---|
| USDC | mint + freeze authority live, deep & widely held | NO BLOCKING FINDING |
| WSOL | supply 0 at rest, deep pool | NO BLOCKING FINDING |
| CAHX | `mintAuthority` live, supply 27,842, 6 holders | **DO NOT TRADE** |
| VNTX | `mintAuthority` + `freezeAuthority` live, 4 holders | **DO NOT TRADE** |
| XYZON | `mintAuthority` live, supply **7 tokens**, 11 holders | **DO NOT TRADE** |
| DARX | `mintAuthority` + `freezeAuthority` live, 3 holders | **DO NOT TRADE** |

Two clear, four blocked, identical rules — the difference is measured scale.
Fixture data for the blocked set is committed at
`tests/fixtures/live_authorities.json` so the demo is reproducible offline.

---

## Layout

```
groundtruth/
├── src/
│   ├── cli.py             arg parsing, exit codes
│   ├── coingecko.py       market plane, throttling, 429 handling
│   ├── solana_rpc.py      chain plane, retry/backoff
│   ├── risk.py            issuer classification + all rules + Verdict
│   ├── scout.py           discovery + per-token audit orchestration
│   ├── report.py          Markdown memo, Telegram brief
│   ├── dashboard.py       self-contained HTML
│   └── known_assets.py    curated fallback, explicitly labelled
├── tests/
│   ├── test_risk.py       16 tests, stdlib unittest
│   └── fixtures/          real on-chain snapshots
├── screenshots/
└── out/                   generated reports
```

## Licence

MIT.
