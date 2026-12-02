# groundtruth

**An audit of the aggregator.** CoinGecko publishes a claim about a Solana token.
Solana is the authority. groundtruth runs on a schedule, compares the two, and
reports the disagreements — plus the hazards the claim structurally cannot see.

Built for the [Long Tail: AI Agents with Coingecko Data](https://superteam.fun/earn/listing/long-tail-ai-agents-with-coingecko-data)
hackathon, AI Agents track.

![dashboard](screenshots/dashboard.png)

<p align="center">
  <img src="screenshots/cli-dangerous.png" width="47%" alt="a token whose authority claim cannot be verified and whose extensions block sales">
  <img src="screenshots/cli-usdc.png" width="47%" alt="a token where the claim and the ledger agree">
</p>
<p align="center"><em>Same audit, opposite verdicts. The difference is what the two planes actually say.</em></p>

---

## Why this exists, and why it changed shape

The original idea was a pool scout: read the mint account over Solana RPC and
warn about live mint and freeze authorities that a liquidity screener would miss.
That was a real gap — until CoinGecko shipped `/onchain/networks/{net}/tokens/{addr}/info`,
which returns `mint_authority`, `freeze_authority` and holder distribution
directly. Once the aggregator publishes the safety fields, "we read the chain" is
not a product. It is a duplicate.

The interesting question survives, though, and it is a better one:

> An index publishes a claim. A claim can be stale, or incomplete, or simply
> wrong. What reads the ledger and checks?

**That is the product.** groundtruth treats CoinGecko as one of two planes and
makes the comparison the output. It is a monitoring agent for the gap between
what an index says and what a chain enforces.

Three deliverables, one per failure mode:

| failure mode | what groundtruth does |
|---|---|
| The claim is stale or wrong | compares claim vs ledger per token, names which plane said what |
| The claim is structurally blind | reads Token-2022 extensions, which `/info` does not report |
| Nobody is watching | runs on cron, keeps state, reports only deltas, exits non-zero on new criticals |

---

## Live evidence

Two tokens pulled from live feeds during a real run, both with CoinGecko
reporting no usable authority state:

| token | CoinGecko `/info` | Solana ledger | Token-2022 extensions | verdict |
|---|---|---|---|---|
| `SI` `DEW9dSN6…WDP` | `mint_authority: null`, `freeze_authority: null` | revoked / revoked | `transferFeeConfig` | **DO NOT TRADE** |
| `BRK.Bx` `Xs6B6zaw…45x` | `mint_authority: null`, `freeze_authority: null` | **live / live** | `permanentDelegate`, `defaultAccountState`, `transferHook`, `pausableConfig`, `confidentialTransferMint`, `scaledUiAmountConfig` | **DO NOT TRADE** — 6 critical |

`BRK.Bx` is the case that makes the point. An authority-only review sees a token
whose current state cannot be verified. The ledger shows both authorities live
**and** six extensions, including `permanentDelegate` — a third party can move or
burn tokens out of any holder's account — and `transferHook`, a program invoked
on every transfer that can reject it. Selling is not guaranteed to work, and
nothing in the aggregated payload says so.

Both tokens were found by scanning live feeds, not chosen by hand. `BRK.Bx` came
from `trending_pools`, `SI` from `megafilter`.

![The dashboard: two planes side by side, with the extensions the claim cannot express](screenshots/dashboard.png)

The same two cases in the terminal, where the memo is rendered:

![BRK.Bx — six critical Token-2022 findings, verdict do not trade](screenshots/cli-dangerous.png)

And the control that keeps the tool honest — USDC, where the claim is correct
and the verdict is consistent. A tool that flagged USDC would be worthless:

![USDC — claim and ledger agree, verdict consistent](screenshots/cli-usdc.png)

---

## Built during the hackathon

The first commit is dated **2026-12-02**, inside the build window (from 1 Dec).
This is a new project, not an existing one with a feature bolted on, so no
separate "what was added since 1 Dec" section applies. For completeness, the
work done after the first commit that shaped the shipped product:

| commit | what changed |
|---|---|
| `adfc80f` | the agent: claim-vs-ledger comparison, stateful, exit-code alarm |
| `eb0aebd` | read Token-2022 extensions instead of disclaiming them |
| `0edf7e9` | replaced the demo with a live aggregator audit |
| `303d52d` | re-recorded the video against the current code, added narration |
| `0cd9e9a` | one verdict vocabulary; removed the retired product's wording |

The retired product is not hidden: the "Why this exists, and why it changed
shape" section above explains what it originally was and why the premise broke.

---

## The rule the whole codebase is built around

**A missing plane is not agreement. Unknown is not safe.**

This is not a slogan; it is the bug this project hit twice and now pins with
tests.

- `/tokens/{addr}/info` returns `401` without an Analyst key. The first
  implementation compared an empty claim against a live ledger and returned
  `consistent` — turning an outage into a clean bill of health.
- CoinGecko answers `200` for some brand-new mints but returns `null` for both
  authority fields. The ledger answers `revoked`. The second implementation
  scored that as agreement too: two unknowns silently treated as a match.

Both now produce `inconclusive`, and `consistent` additionally requires that at
least one field was actually compared on both sides:

```python
def test_missing_claim_never_reports_consistent(self):
    ledger = ledger_parsed(mint_auth="SomeLiveAuthorityKey")
    findings = compare(CLAIM_DOWN, ledger, "mint1", "SYN")
    verdict, _ = verdict_of(findings, CLAIM_DOWN, ledger)
    self.assertNotEqual(verdict, "consistent")

def test_null_claim_fields_never_report_consistent(self):
    # real mints that triggered this: '中文币', 'W', 'BUTTHOLE'
    self.assertEqual(comparable_pairs(claim, ledger), 0)
    self.assertEqual(verdict_of(findings, claim, ledger)[0], "inconclusive")
```

Four verdicts, and the distinction between the last two is the point:

| verdict | meaning |
|---|---|
| `do not trade` | a critical disagreement, or a hazard the claim cannot express |
| `caution` | an open question that changes the risk picture |
| `consistent` | both planes were read and at least one field was compared and agreed |
| `inconclusive` | a plane was unreadable, or nothing was comparable — **not a pass** |

Without an API key every token comes back `inconclusive` and the brief says why.
That is the correct behaviour, not a bug to work around.

---

## How it works

```
   ┌──────────────────────────────────────────────────────────┐
   │  discover         new_pools / trending_pools / megafilter │
   │                   fallback to seed, always labelled       │
   └──────────────────────┬───────────────────────────────────┘
                          ▼
   ┌──────────────────────────────────────────────────────────┐
   │  CLAIM PLANE            LEDGER PLANE                     │
   │  CoinGecko              Solana RPC                       │
   │  /tokens/{addr}/info    getAccountInfo (jsonParsed)      │
   │  ├ mint_authority       ├ mintAuthority                  │
   │  ├ freeze_authority     ├ freezeAuthority                │
   │  ├ holders.count        ├ supply / decimals              │
   │  └ distribution         └ Token-2022 extensions          │
   │                                                          │
   │              ▼ compare, field by field ▼                 │
   │   disagreement · blind spot · unknown → verdict          │
   └──────────────────────┬───────────────────────────────────┘
                          ▼
   ┌──────────────────────────────────────────────────────────┐
   │  diff against state  →  report only what changed         │
   │  brief.md · memos/ · latest.json · agent-state.json       │
   │  deliver: Telegram / webhook   exit 1 on new critical    │
   └──────────────────────────────────────────────────────────┘
```

Every finding carries `rule`, `severity`, the `claim` value, the `ledger` value,
`owner: groundtruth` (because a verdict is ours, not a CoinGecko field) and the
raw `evidence`. Findings sort by severity, never by execution order.

---

## Run it

No dependencies. Python 3.10+ standard library only.

```bash
git clone https://github.com/kaka0608/groundtruth && cd groundtruth

export COINGECKO_API_KEY=...   # Analyst tier; without it the claim plane is blind

# the agent: one cycle, ready for cron
python3 -m src.cli agent --once --limit 8 --out out/agent

# or run forever on a host without cron
python3 -m src.cli agent --loop --interval 3600

# the demo sequence (~90s, every number live)
python3 demo/demo_audit.py

# one token, full memo
python3 -m src.cli audit EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v

# tests
python3 -m unittest discover -s tests -v
```

The recorded demo is regenerated from the same code paths:

```bash
python3 demo/record_demo.py --pace 1.75 -o demo/groundtruth-demo.mp4  # 87s, silent
python3 demo/add_narration.py                                        # + narration, 84s
```

Both execute the real commands and pipe real output into the frames — the video
is a recording of actual runs, not a hand-written transcript. `--pace 1.75`
exists because the narration needs 85 seconds and the silent cut came out at 53;
pacing only the holds was not enough, typing dominates the runtime.

```cron
# every 6 hours. exit 1 = a NEW critical disagreement, which is how the job
# itself becomes the alarm. A standing finding does not re-fire, so this does
# not cry wolf every run.
0 */6 * * * cd /path/to/groundtruth && /usr/bin/python3 -m src.cli agent --once >> /tmp/gt-agent.log 2>&1
```

### Why it is an agent and not a script

- **It picks the targets.** `new_pools`, then `trending_pools`, then
  `megafilter`. A fallback to the curated seed is labelled `seed:fallback` in the
  output — never disguised as live discovery.
- **It keeps state.** `agent-state.json` holds a fingerprint per mint (mint +
  verdict + sorted rule names). The next run diffs against it.
- **It reports deltas.** The brief opens with `N change(s)` or `no change`.
  A monitor that repeats yesterday's findings gets muted.
- **It delivers.** `TG_TOKEN` + `TG_CHAT` for Telegram, or `AGENT_WEBHOOK` for
  anything that takes JSON. With neither set it writes to disk and says so — it
  never claims to have sent something it did not send.
- **It fails loudly.** A new critical disagreement exits `1`.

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

`.env.example` carries the same four variables with empty values. No key is
ever committed: the repo is scanned for the key string before every push, and
`.env` is gitignored.

### Rebuild the committed dashboard

`out/index.html` is the page a reader opens first, so it is committed. It is
also reproducible from one command, which is how it stays honest:

```bash
python3 demo/build_dashboard.py    # discovers hazard tokens live, then renders
```

---

## How Coingecko API is used

CoinGecko is not decoration here — it is one half of the comparison, and the
half that makes the product meaningful. Without a published claim there is
nothing to audit.

| endpoint | what it provides | where in code |
|---|---|---|
| `GET /onchain/networks/{net}/tokens/{addr}/info` | **the claim**: `mint_authority`, `freeze_authority`, holder count, distribution, `gt_score` | `coingecko.token_info_full()` → `crosscheck.extract_claim()` |
| `GET /onchain/networks/{net}/new_pools` | live candidate discovery | `agent.discover()` |
| `GET /onchain/networks/{net}/trending_pools` | established-token discovery — where the hazard examples came from | `agent.discover()`, `demo.find_hazard_tokens()` |
| `GET /onchain/pools/megafilter` | server-side pre-filter, keeps the audit list affordable | `agent.discover()` |
| `GET /onchain/networks/{net}/tokens/{addr}` | price, FDV, reserve — market context | `coingecko.token_info()` |
| `GET /onchain/simple/networks/{net}/token_price/{addrs}` | DEX-derived price, no CEX listing needed | `coingecko.onchain_token_price()` |

**Attribution.** On-chain data is attributed with the phrasing from
[CoinGecko's attribution guide](https://brand.coingecko.com/resources/attribution-guide):
*"On-chain data provided by GeckoTerminal"* and *"Powered by Coingecko API"*,
hyperlinked, on every brief and memo. The strings live in one place
(`crosscheck.py`) and are imported, so renderers cannot drift apart.

**Label ownership.** `KIT.md` requires that computed labels be declared as the
builder's own. Every renderer prints:

> *Verdicts, severity levels and rule names on this page are computed by
> groundtruth, not fields returned by CoinGecko API.*

**Naming trap, documented because it cost time.** `pro-api.coingecko.com` and the
`x-cg-pro-api-key` header are the *platform*, not the tier. Every paid plan —
Lite, Analyst, Pro, Enterprise — uses them. Which tier a key is on shows up in
which endpoints answer: `megafilter` and `top_holders` are Analyst-and-above.

---

## How Solana is used

Solana is the **authority plane**. It is the only thing that can contradict the
index, because it is the only thing the index is describing.

| RPC method | what it provides | why it decides the verdict |
|---|---|---|
| `getAccountInfo` (`jsonParsed`) | `mintAuthority`, `freezeAuthority`, `supply`, `decimals`, owner program, **and the Token-2022 extension list** | the live ability to mint, freeze, pause or hook transfers is the mechanism itself |
| `getTokenLargestAccounts` | top holder balances | concentration — one account holding most supply *is* the exit market |
| `getTokenSupply` | cross-check on supply | reconcile before dividing concentration |

### Token-2022 is not a footnote, it is most of the feed

Every mint in the live `new_pools` feed during this build was Token-2022. An
earlier version of this audit merely *disclaimed* extensions — "not inspected" —
which meant that disclaimer covered the majority of the product's own output.
`jsonParsed` already returns the extension list; it simply was not being read.

Now each extension is classified:

| extension | why it is critical |
|---|---|
| `permanentDelegate` | a third party can move or burn tokens from any account |
| `transferHook` | a program runs on every transfer and can reject it |
| `defaultAccountState` | new accounts can start frozen and stay frozen |
| `pausableConfig` | the issuer can halt every transfer at will |
| `transferFeeConfig` | the issuer can take a cut of every transfer |
| `confidentialTransferMint` | balances and amounts are hidden from inspection |
| `nonTransferable` | tokens cannot be transferred at all after minting |
| `interestBearingConfig` | balances can be rebased by the issuer |
| `scaledUiAmountConfig` | the displayed balance can be rescaled by the issuer |

`metadataPointer`, `tokenMetadata`, `mintCloseAuthority` and `immutableOwner` are
benign and reported as `info`. **Any extension not on either list is `medium`,
never assumed benign** — a Token-2022 extension this audit has not seen is an
open question, not a pass.

This is exactly the class of hazard an aggregator cannot express: both
authorities can read `revoked` and the token still cannot be freely sold.

---

## What the audit deliberately does not know

An audit that says "no problems" while silently missing data is worse than no
audit. Every report carries its gaps explicitly:

- holder distribution unavailable from the index
- index returned no authority claim for this token
- an unrecognised Token-2022 extension was present
- the ledger could not be parsed as an SPL mint

And one anomaly worth naming: WSOL reports **supply 0** on-chain while trading at
market price. That is correct — wrapped native supply is minted on wrap and
burned on unwrap, so the mint sits at zero at rest. It is reported as an
explanation rather than divided by, which is what a naive screener does.

---

## Verification

```
$ python3 -m unittest discover -s tests -v
Ran 39 tests in 0.019s
OK
```

Three test files, and the ones that matter are the honesty tests:

| file | tests | what it pins |
|---|---|---|
| `tests/test_risk.py` | 16 | issuer classification, same flag → opposite verdicts by scale |
| `tests/test_crosscheck.py` | 23 | missing plane ≠ agreement, null ≠ match, hazards are critical, unknown extensions are not benign |

Live run, USDC and BONK, both planes read with a real Analyst key:

| token | CoinGecko claim | Solana ledger | verdict |
|---|---|---|---|
| USDC | `mint_authority: yes`, `freeze_authority: yes`, 9,630,089 holders | live / live | `consistent` |
| BONK | revoked / revoked, 1,021,342 holders | revoked / revoked | `consistent` |

USDC is the honest boring case: Circle really does hold both authorities, the
claim is accurate, and the audit says so. A tool that flagged USDC would be
useless.

---

## Layout

```
groundtruth/
├── src/
│   ├── cli.py             arg parsing, exit codes, agent entry point
│   ├── agent.py           autonomous cycle: discover, audit, diff, deliver
│   ├── crosscheck.py      claim vs ledger comparison, extensions, verdicts, renders
│   ├── coingecko.py       claim plane, throttling, host auto-detect
│   ├── solana_rpc.py      ledger plane, retry/backoff, extension classification
│   ├── risk.py            legacy scale rules (kept: priced, held, tested)
│   ├── scout.py           candidate discovery
│   ├── report.py          Markdown memo, brief
│   ├── dashboard.py       self-contained HTML
│   └── known_assets.py    curated fallback, explicitly labelled
├── tests/
│   ├── test_risk.py       16 legacy rule tests
│   ├── test_crosscheck.py 23 tests, incl. the two "missing ≠ match" regressions
│   └── fixtures/          real on-chain snapshots
├── demo/
│   ├── demo_audit.py      the live demo — every number from a real call
│   ├── record_demo.py     renders the video from real command output
│   ├── add_narration.py   TTS narration, measured against the cut
│   └── make_shots.py      renders the screenshots from real output
├── screenshots/
└── out/                   generated reports (index.html is committed)
```

## Licence

MIT.
