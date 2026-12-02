# Submission answers — Long Tail: AI Agents with Coingecko Data

Paste these into the Superteam Earn submission form. Everything here is accurate
as of 2026-12-02 and matches the committed repo.

---

## 3. Project name and one-line pitch

**groundtruth** — On-chain verified Solana pool scout. A screener tells you a
token's liquidity; groundtruth tells you whether that liquidity can be exited, by
reading the mint account on Solana and reporting where the ledger contradicts the
market.

---

## 4. What role does Coingecko API play in your project?

CoinGecko is the **market plane** — half of the audit, not a decoration.

**Endpoints used:**

- `GET /onchain/networks/solana/tokens/{address}` — name, symbol, price, FDV, and
  `total_reserve_in_usd`. This is where the liquidity figure comes from, and the
  liquidity figure is the thing the on-chain checks get compared *against*.
- `GET /onchain/networks/solana/tokens/{address}/pools` — per-pool reserve, used
  as a fallback when the token endpoint reports no reserve.
- `GET /onchain/simple/networks/solana/token_price/{addresses}` — DEX-derived
  price, so a token does not need a CEX listing to be priced.
- `GET /onchain/networks/solana/new_pools` — candidate discovery (Analyst tier).
- `GET /onchain/pools/megafilter` — server-side pre-filter so the expensive
  on-chain audit only runs on plausible candidates (Analyst tier).
- `GET /onchain/networks/solana/trending_pools` — secondary discovery signal.

**Why it drives the product, not just decorates it:** the core finding is a
*disagreement* between two planes. Without CoinGecko there is no market claim to
disagree with — the product would collapse into a plain mint-authority checker.
The headline cross-plane rule (`plane.mint_vs_liquidity`) fires precisely when
CoinGecko reports deep liquidity while Solana reports a live mint authority: the
market prices the token as tradeable and the deployer can still dilute it to zero.

**Attribution:** every rendered figure names its plane inline — `(CoinGecko)` on
price and liquidity, `(Solana RPC)` on supply and authorities — and each memo ends
with a Sources block repeating the exact endpoint. The dashboard prints a source
tag beside every fact.

**Rate-limit handling that is itself a design decision:** when CoinGecko returns
429 the liquidity value is stored as `None` and rendered as **"unknown"**, never
as zero. A data outage and an empty pool are different facts — `liquidity.unavailable`
is LOW severity, `liquidity.none` is HIGH. A unit test asserts this distinction,
because conflating them turns an API hiccup into a false scare finding.

---

## 5. How does your project use Solana?

Solana is the **chain plane** — the half of the audit no aggregator can supply.
Read over JSON-RPC against `https://api.mainnet-beta.solana.com`:

- `getAccountInfo` (`jsonParsed`) — `mintAuthority`, `freezeAuthority`, `supply`,
  `decimals`, owner program. A non-null `mintAuthority` is the deployer's live
  ability to mint unlimited supply; a non-null `freezeAuthority` lets them freeze
  a holder's account so it cannot transfer out while the market still shows a price.
- `getTokenLargestAccounts` — top holder balances, for concentration.
- `getTokenSupply` — cross-check before dividing concentration percentages.

**Findings that exist only because we read the chain:**

- `mint.authority_live` — supply can be inflated at will
- `mint.freeze_live` — holder accounts can be frozen (honeypot switch)
- `holders.concentration` — a single account holds N% of supply
- `plane.mint_vs_liquidity` — the cross-plane finding: market prices it as
  tradeable, chain says the deployer can still mint. Both true at once; the
  second decides the outcome.
- `plane.supply_mismatch` — reported FDV disagrees with price × on-chain supply

Token-2022 mints are detected by owner program
(`TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb`) and, when unparsed, reported as a
disclosure gap rather than assumed safe.

**Verified discrimination on mainnet:** of six real tokens audited, USDC and WSOL
came back `NO BLOCKING FINDING` while CAHX, VNTX, XYZON and DARX came back
`DO NOT TRADE` — same rules, different measured scale. XYZON has a live mint
authority over a supply of **seven tokens**.

---

## 6. Team members' X handles

> **[FILL IN]** — needs the operator's X handle(s).

---

## 7. Any feedback on building with Coingecko API? (optional)

**1. The public tier rate limit makes onchain endpoints unusable without a key.**
`/onchain/networks/solana/new_pools` returns `401 Requests without API key are not
allowed` even though sibling onchain endpoints like
`/onchain/networks/solana/tokens/{addr}` work unauthenticated. That asymmetry is
not documented and cost time — an unauthenticated GET on `new_pools` returns a
plain 401 with no hint that the rest of the onchain surface is open.

**2. 429 responses carry no `Retry-After` header.**
The body is
```json
{"status":{"error_code":429,"error_message":"You've exceeded the Rate Limit..."}}
```
with no machine-readable reset. A `Retry-After` or `reset_at` field would let
clients back off correctly instead of guessing. Right now a public-tier client
must poll blindly, and the burst limit is aggressive enough (a 7-endpoint sweep
trips it) that guessing wastes minutes.

**3. `total_reserve_in_usd` is present but not always populated.**
On `/onchain/networks/solana/tokens/{addr}` the field exists but is empty for
some tokens that *do* have pools. Falling back to
`/tokens/{addr}/pools` and taking `max(reserve_in_usd)` works, but a client has to
discover that by trial. Documenting "reserve may be absent even when pools exist,
use the pools endpoint" would save that discovery.

**4. Suggestion: expose authority state in the token payload.**
`/onchain/networks/solana/tokens/{addr}` already returns `total_supply` and
market data. Adding `mint_authority_present: bool` and
`freeze_authority_present: bool` — both trivially derivable from the mint account
— would let a whole class of safety tooling be built without a separate RPC
dependency. It is the single highest-value field an aggregator could expose for
Solana token safety, and it costs one `getAccountInfo` per token server-side.

---

## Submission links

- **Public GitHub repository:** https://github.com/kaka0608/groundtruth
- **Demo video (≤3 min):** [FILL IN after upload] — file ready at
  `demo/groundtruth-demo.mp4` (51 s, 2.8 MB, 1600×1000 H.264)
- **Live app / demo:** the dashboard is a static HTML file in the repo
  (`out/index.html`); the runnable artefact is the CLI, so the repo link covers it.

## README checklist (from the rules)

- [x] Setup steps — `README.md` → "Run it", zero dependencies
- [x] `.env.example` with no real keys
- [x] "How Coingecko API is used" section
- [x] "How Solana is used" section
- [x] 2–4 screenshots or GIFs — `screenshots/dashboard.png`, `cli-dangerous.png`,
  `cli-usdc.png`, `tests.png`
- [x] Attribution of Coingecko data wherever shown
- [x] What was built from 1 Dec (this is a new project, so: everything)
