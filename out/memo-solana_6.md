# ?

`solana_63DwSgtXvTmgspQfzREoBAgbhXUhzHAPtv4vMDzSpump`  ·  audited 2026-12-02 11:58 UTC

**DO NOT TRADE** — a critical control is still with the deployer.

| | |
|---|---|
| Issuer class | `unknown` _(measured)_ |
| DEX liquidity | unknown — CoinGecko returned no pool _(unavailable)_ |

**Findings:** 🔴 CRITICAL 1 · ⚪ LOW 2

## Findings

### 🔴 CRITICAL — Mint account does not exist on-chain

The address does not resolve to an account on Solana mainnet. Any price shown for it is not tradeable.

_Evidence:_ `mint`=solana_63DwSgtXvTmgspQfzREoBAgbhXUhzHAPtv4vMDzSpump

_Reproduce:_ curl -s -X POST https://api.mainnet-beta.solana.com -H "Content-Type: application/json" -d '{"jsonrpc":"2.0","id":1,"method":"getAccountInfo","params":["solana_63DwSgtXvTmgspQfzREoBAgbhXUhzHAPtv4vMDzSpump",{"encoding":"jsonParsed"}]}'

### ⚪ LOW — Holder concentration could not be read

getTokenLargestAccounts returned nothing. Treat concentration as unknown, not as safe.

### ⚪ LOW — Liquidity could not be read

CoinGecko did not return pool data for this token (rate limit or no indexed pool). Depth is unknown, not zero. Do not size a position against an unknown pool.

_Evidence:_ `reason`=token_pools: HTTP 401

## What this audit does not know

- Mint account unparsed — authority state unknown
- Holder distribution unavailable
- No pool liquidity reported by CoinGecko

## Sources

- Solana RPC `getAccountInfo` (jsonParsed) — mint authority, freeze authority, supply
- Solana RPC `getTokenLargestAccounts` — holder concentration
- CoinGecko `/onchain/networks/solana/tokens/solana_63DwSgtXvTmgspQfzREoBAgbhXUhzHAPtv4vMDzSpump` — price, FDV, reserve

_Data from CoinGecko API. On-chain state read directly from Solana mainnet-beta._