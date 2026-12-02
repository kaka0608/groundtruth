# WSOL — Wrapped SOL

`So11111111111111111111111111111111111111112`  ·  audited 2026-12-02 11:52 UTC

**NO BLOCKING FINDING** — checks passed on the evidence available below.

| | |
|---|---|
| Issuer class | `established` _(measured)_ |
| Price | $72.22 _(CoinGecko)_ |
| DEX liquidity | $16.10B _(CoinGecko)_ |

**Findings:** ⚪ LOW 1 · 🟢 OK 4

## Findings

### ⚪ LOW — Holder concentration could not be read

getTokenLargestAccounts returned nothing. Treat concentration as unknown, not as safe.

### 🟢 OK — Mint authority revoked

mintAuthority is null, so total supply is fixed. This one cannot be inflated.

_Evidence:_ `supply_ui`=0.0

### 🟢 OK — Freeze authority revoked

freezeAuthority is null. Holders cannot be individually frozen.

_Evidence:_ 

### 🟢 OK — Liquidity $16101.45M

$16101.45M pooled. A $1,000 position is 0.00% of the pool.

_Evidence:_ `liquidity_usd`=16101451898.403337

_Reproduce:_ curl -s 'https://api.coingecko.com/api/v3/onchain/networks/solana/tokens/So11111111111111111111111111111111111111112'

### 🟢 OK — On-chain supply is zero while a market price exists

Total supply reads 0 on-chain but CoinGecko reports a price and $16101.45M of liquidity. This is the normal signature of a wrapped-native token (supply is minted on wrap and burned on unwrap, so the mint sits at zero at rest) or a fully burned supply. Not a failure of the audit — but it means FDV and market-cap figures for this token are not derived from on-chain supply and should not be compared against it.

_Evidence:_ `supply_ui`=0, `price_usd`=72.2225847323, `liquidity_usd`=16101451898.403337

## What this audit does not know

- Holder distribution unavailable

## Sources

- Solana RPC `getAccountInfo` (jsonParsed) — mint authority, freeze authority, supply
- Solana RPC `getTokenLargestAccounts` — holder concentration
- CoinGecko `/onchain/networks/solana/tokens/So11111111111111111111111111111111111111112` — price, FDV, reserve

_Data from CoinGecko API. On-chain state read directly from Solana mainnet-beta._