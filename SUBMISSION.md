# Submission answers — Long Tail: AI Agents with Coingecko Data

Paste these into the Superteam Earn submission form. Everything here is accurate
as of 2026-12-02 and matches the committed repo.

---

## 3. Project name and one-line pitch

**groundtruth** — An audit of the aggregator. CoinGecko publishes a safety claim
about a Solana token; Solana is the authority. groundtruth runs on a schedule,
compares the two, and reports where they disagree — plus the Token-2022 hazards
that `/tokens/{addr}/info` structurally cannot express.

---

## 4. What role does Coingecko API play in your project?

CoinGecko is **one of the two planes being compared** — the claim side. The
product does not exist without it: with no published claim there is nothing to
audit and the tool collapses into a plain mint-authority checker.

The important detail is that we treat CoinGecko's data as a *claim to be
verified*, not as ground truth. That is the whole design.

**Endpoints used:**

- `GET /onchain/networks/solana/tokens/{address}/info` — **the core endpoint**.
  Returns `mint_authority`, `freeze_authority`, `holders.count`,
  `distribution_percentage`, `gt_score`. This is the claim that
  `crosscheck.extract_claim()` parses and the ledger is compared against.
- `GET /onchain/networks/solana/new_pools` — live candidate discovery.
- `GET /onchain/networks/solana/trending_pools` — established-token discovery.
  Both hazard examples in the demo came from here and from `megafilter`.
- `GET /onchain/pools/megafilter` — server-side pre-filter, keeps the audit list
  affordable.
- `GET /onchain/networks/solana/tokens/{address}` — price, FDV, reserve.
- `GET /onchain/simple/networks/solana/token_price/{addresses}` — DEX-derived
  price, no CEX listing required.

**Why it drives the product:** the headline finding is a *disagreement* between
two planes. `audit.mint_authority_optimistic` fires when the index reports no
mint authority while the ledger shows one live — a buyer sizing a position on
the index's claim is exposed to dilution the index says cannot happen. The
mirror rule, `audit.mint_authority_pessimistic`, fires when the index is more
cautious than the chain; it is reported as `info`, because being wrong in the
safe direction is a staleness problem, not a hazard.

**Attribution:** the accepted phrasing from CoinGecko's attribution guide —
*"On-chain data provided by GeckoTerminal"* and *"Powered by Coingecko API"*,
hyperlinked — appears on every brief, every memo and the dashboard footer. The
strings are defined once in `crosscheck.py` and imported by the renderers so
they cannot drift.

**Label ownership** (per `KIT.md`): every renderer states that verdicts,
severity levels and rule names are computed by groundtruth, not returned by
CoinGecko. Each finding also carries `owner: "groundtruth"` in its JSON.

**Rate-limit honesty:** on a 429 the field becomes `None` and renders as
**"unknown"**, never zero. A data outage and an empty pool are different facts.
More importantly, an unreadable plane produces `inconclusive`, not `consistent` —
a test pins this shut.

---

## 5. How does your project use Solana?

Solana is the **authority plane** — the only thing that can contradict the index,
because it is the only thing the index is describing. Read over JSON-RPC against
`https://api.mainnet-beta.solana.com`:

- `getAccountInfo` (`jsonParsed`) — `mintAuthority`, `freezeAuthority`, `supply`,
  `decimals`, owner program, **and the Token-2022 extension list**.
- `getTokenLargestAccounts` — top holder balances, for concentration.
- `getTokenSupply` — cross-check before dividing concentration percentages.

**Findings that exist only because we read the chain:**

- `audit.token2022_<extension>` — **critical**. Token-2022 hazards live in
  extensions, not in authority fields. `permanentDelegate` lets a third party
  move or burn tokens from any holder's account; `transferHook` runs a program on
  every transfer that can reject it; `pausableConfig` halts all transfers;
  `defaultAccountState` can start new accounts frozen.
- `audit.token2022_unknown_extension` — **medium**. An extension this audit does
  not recognise is an open question, never assumed benign.
- `audit.claim_missing_*` — the index answered but carried no usable authority
  value, so its position cannot be verified.
- `audit.mint_authority_optimistic` / `audit.freeze_authority_optimistic` —
  **critical**. The index says the hazard is gone; the chain says it is live.
- `audit.holders_freshness` — holder distribution is a snapshot with a timestamp,
  not a live count.

**Why this needed Token-2022, not just authorities:** every mint in the live
`new_pools` feed during this build was Token-2022. An earlier version of the
audit merely *disclaimed* extensions; that disclaimer covered most of the
product's own output. `jsonParsed` already returns the extension list — reading
it is what turned the audit from a disclaimer into a finding.

**Live evidence (real mainnet data, 2026-12-02):**

| token | CoinGecko `/info` | Solana ledger | extensions | verdict |
|---|---|---|---|---|
| `BRK.Bx` `Xs6B6zaw…45x` | no mint/freeze claim | **live / live** | `permanentDelegate`, `defaultAccountState`, `transferHook`, `pausableConfig`, `confidentialTransferMint`, `scaledUiAmountConfig` | **DO NOT TRADE**, 6 critical |
| `SI` `DEW9dSN6…WDP` | no mint/freeze claim | revoked / revoked | `transferFeeConfig` | **DO NOT TRADE** |
| USDC | `yes` / `yes`, 9.6M holders | live / live | `metadataPointer`, `tokenMetadata` | `consistent` |
| BONK | revoked / revoked, 1.02M holders | revoked / revoked | — | `consistent` |

USDC and BONK are the honest boring case: the claim is accurate and the audit
says so. A tool that flagged USDC would be useless.

---

## 6. Team members' X handles

> **[@rakatzy](https://x.com/rakatzy)** — *(confirm before submitting)*

---

## 7. Any feedback on building with Coingecko API? (optional)

**1. `/tokens/{addr}/info` is excellent, and it obsoleted our original pitch.**
Genuinely: shipping `mint_authority`, `freeze_authority` and holder distribution
in one payload is the right call, and it saved us an RPC round-trip per token.
It also killed our first product idea — reading the mint account ourselves — the
moment we found it. That is a compliment, not a complaint, but it does mean
anything built on "the aggregator doesn't have this" needs to re-check the
endpoint list before shipping.

**2. Token-2022 extensions are the gap that remains.** `/info` reports the
authority pair but not the extension list. On Solana, `permanentDelegate`,
`transferHook`, `pausableConfig` and `defaultAccountState` restrict holders
*without touching either authority* — so a token can show `mint_authority: no,
freeze_authority: no` and still be unsellable. Since
`getAccountInfo(jsonParsed)` returns the extension list for free, surfacing even
a boolean like `has_transfer_hook` / `has_permanent_delegate` would let a whole
class of safety tooling be built on the aggregated payload alone. This is the
single highest-value addition for Solana token safety, and it is one extra field.

**3. Public-tier asymmetry on the onchain surface costs real time.**
`/onchain/networks/solana/new_pools` returns `401 Requests without API key are
not allowed`, while sibling endpoints such as
`/onchain/networks/solana/tokens/{addr}` answer unauthenticated. The asymmetry is
not documented and the 401 body carries no hint that the rest of the surface is
open. A per-endpoint tier table would save that discovery.

**4. `pro-api.coingecko.com` / `x-cg-pro-api-key` reads as "Pro tier" but is the
platform.** Every paid plan uses it, including Analyst. The error when a paid key
is sent to `api.coingecko.com` is `10010` and does say to switch hosts — that
part is good — but the header name leads people to mislabel their own tier. We
did, out loud, before checking which endpoints answered. Minor, and worth a line
in the auth docs.

**5. 429 responses carry no `Retry-After`.** The body is
```json
{"status":{"error_code":429,"error_message":"You've exceeded the Rate Limit..."}}
```
with no machine-readable reset. A `Retry-After` header or `reset_at` field would
let clients back off correctly instead of guessing.

---

## Submission links

- **Public GitHub repository:** https://github.com/kaka0608/groundtruth
- **Demo video (≤3 min):** ⚠️ **needs upload** — the file is rendered and ready at
  `demo/groundtruth-demo-narrated.mp4` (84 s, 4.4 MB, 1600×1000 H.264 + AAC
  narration, mean volume −20.3 dB). It must be uploaded to YouTube / Loom / X
  because the form requires a public URL.
- **Live app / demo:** the dashboard is a static HTML file in the repo
  (`out/index.html`); the runnable artefact is the CLI, so the repo link covers it.

## Video — what it shows, in order

Rendered from real command output, 9 beats, 84 s:

| # | beat | what is on screen |
|---|---|---|
| 1 | CoinGecko publishes the authority itself | `audit USDC` — the claim is read, not assumed |
| 2 | so reading the chain is not a product | the comparison is |
| 3 | USDC: claim accurate | `consistent`, both planes agree |
| 4 | BRK.Bx: the index has **no** claim | silence is not a clean bill |
| 5 | ledger says both live + 6 extensions | `permanentDelegate`, `transferHook`, … |
| 6 | SI: authorities revoked, `transferFeeConfig` | still not sellable at the shown price |
| 7 | runs on cron, remembers, reports deltas | `agent --once`, `0 changed` on a repeat run |
| 8 | missing plane is not agreement | the two regression tests |
| 9 | two planes, one comparison | attribution |

## README checklist (from the rules)

- [x] Setup steps — `README.md` → "Run it", zero dependencies
- [x] `.env.example` with no real keys (mode 644 so it reads on clone)
- [x] "How Coingecko API is used" section — endpoint table + attribution + label ownership
- [x] "How Solana is used" section — RPC method table + the Token-2022 extension table
- [x] 2–4 screenshots — three shown in the README: `dashboard.png`,
  `cli-dangerous.png`, `cli-usdc.png` (the other two live in `screenshots/`)
- [x] Attribution of Coingecko data wherever shown — one source of truth in
  `crosscheck.py`, imported by every renderer
- [x] What was built from 1 Dec — stated explicitly: first commit `2026-12-02`,
  so this is a new project and the clause does not apply; the five commits that
  shaped the shipped product are listed anyway

### Checked against the rules, item by item

| rule | status |
|---|---|
| Coingecko API is a core part of the product | ✅ one of the two planes; without a key every verdict is `inconclusive` by design |
| Uses Solana meaningfully | ✅ `getAccountInfo` jsonParsed, `getTokenLargestAccounts`, `getTokenSupply`, Token-2022 extension parsing |
| Runs end to end, judge can run from README | ✅ verified on a clean clone with no key: 39 tests pass, `audit`/`scan` degrade to `inconclusive` instead of lying |
| Grounded, every number traceable | ✅ the demo prints the endpoint next to each figure; nothing hardcoded |
| Acts reliably on its own | ✅ `agent --once` / `--loop`, state file, `0 changed` on a repeat run, exit 1 only on a new critical |
| Design and demo, clear 3-min story | ✅ 84 s narrated video, nine beats |
| No leaked keys | ✅ full git history scanned for the key string: absent |
| No fabricated results | ✅ the whole architecture is about refusing to treat silence as agreement; two regression tests pin it |
| One project, one track | ✅ Long Tail only |
| Public repo | ✅ https://github.com/kaka0608/groundtruth |
| Demo video, viewable by anyone with the link | ⚠️ file ready, needs upload — see above |
