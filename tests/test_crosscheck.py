"""Tests for the aggregator-audit layer (crosscheck) and the agent's honesty rules.

The point of these tests is not coverage. It is to pin down the three ways this
product could lie:

  1. treating a missing source as agreement
  2. treating unknown as safe
  3. reporting a disagreement without naming who claimed what

Every test below exists because one of those was briefly true in this codebase.
"""
from __future__ import annotations

import sys
import unittest

sys.path.insert(0, ".")

from src.crosscheck import (
    comparable_pairs,
    compare,
    extract_claim,
    extract_ledger,
    render_brief,
    render_memo,
    verdict_of,
)


def info_payload(mint_auth="no", freeze_auth="no", holders=1000, top10="30.0",
                 updated="2026-11-01T00:00:00Z"):
    """Build a synthetic /tokens/{addr}/info response.

    SYNTHETIC. These values are hand-written to exercise the comparison logic,
    not sampled from the API. No test here asserts anything about a real token.
    """
    return {
        "data": {
            "attributes": {
                "name": "Synthetic Token",
                "symbol": "SYN",
                "mint_authority": mint_auth,
                "freeze_authority": freeze_auth,
                "gt_score": 42.0,
                "holders": {
                    "count": holders,
                    "distribution_percentage": {"top_10": top10},
                    "last_updated": updated,
                },
                "developer_holding_percentage": "1.5",
                "is_honeypot": "unknown",
            }
        }
    }


def ledger_parsed(mint_auth=None, freeze_auth=None, supply=1_000_000.0):
    """Synthetic RPC-derived ledger dict. None authority == revoked."""
    return extract_ledger({
        "parsed": True,
        "mint_authority": mint_auth,
        "freeze_authority": freeze_auth,
        "supply_ui": supply,
        "decimals": 6,
        "owner_program": "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
    })


CLAIM_OK = {"source": "coingecko:/onchain/tokens/info"}
LEDGER_OK = {"source": "solana:getAccountInfo"}
CLAIM_DOWN = {"source": "coingecko:unavailable"}
LEDGER_DOWN = {"source": "solana:unavailable"}


class TestTriState(unittest.TestCase):
    """Unknown must never collapse into False."""

    def test_missing_claim_field_is_none_not_false(self):
        c = extract_claim({"data": {"attributes": {}}})
        self.assertIsNone(c["mint_authority"])
        self.assertIsNone(c["freeze_authority"])

    def test_yes_no_strings_parse(self):
        c = extract_claim(info_payload(mint_auth="yes", freeze_auth="no"))
        self.assertIs(c["mint_authority"], True)
        self.assertIs(c["freeze_authority"], False)

    def test_unparseable_string_stays_unknown(self):
        c = extract_claim(info_payload(mint_auth="maybe"))
        self.assertIsNone(c["mint_authority"],
                          "an unrecognised value must not become False (safe)")


class TestMissingPlaneIsNotAgreement(unittest.TestCase):
    """The bug this file exists for: 401 on /info produced 'consistent'."""

    def test_claim_unreadable_is_inconclusive(self):
        findings = compare(CLAIM_DOWN, ledger_parsed(), "mint1", "SYN")
        verdict, reason = verdict_of(findings, CLAIM_DOWN, ledger_parsed())
        self.assertEqual(verdict, "inconclusive")
        self.assertIn("blindness", reason)

    def test_ledger_unreadable_is_inconclusive(self):
        claim = extract_claim(info_payload())
        findings = compare(claim, LEDGER_DOWN, "mint1", "SYN")
        verdict, _ = verdict_of(findings, claim, LEDGER_DOWN)
        self.assertEqual(verdict, "inconclusive")

    def test_both_unreadable_is_inconclusive(self):
        verdict, reason = verdict_of([], CLAIM_DOWN, LEDGER_DOWN)
        self.assertEqual(verdict, "inconclusive")
        self.assertIn("Neither", reason)

    def test_missing_claim_never_reports_consistent(self):
        """Regression: with a 401 claim and a live mint authority on the ledger,
        the first implementation said 'index and ledger agree'."""
        ledger = ledger_parsed(mint_auth="SomeLiveAuthorityKey")
        findings = compare(CLAIM_DOWN, ledger, "mint1", "SYN")
        verdict, _ = verdict_of(findings, CLAIM_DOWN, ledger)
        self.assertNotEqual(verdict, "consistent")
        self.assertEqual(verdict, "inconclusive")

    def test_null_claim_fields_never_report_consistent(self):
        """Second occurrence of the same class of bug, found on live data.

        CoinGecko answers 200 for some new tokens but returns null for both
        authority fields. The ledger answers 'revoked'. Nothing was compared,
        yet the first implementation counted that as 'consistent' — two
        unknowns silently treated as a match. Real mints that triggered this:
        '中文币' and 'W' in the new_pools feed.
        """
        claim = extract_claim({"data": {"attributes": {
            "name": "X", "symbol": "X",
            "mint_authority": None, "freeze_authority": None,
        }}})
        claim["source"] = "coingecko:/onchain/tokens/info"
        ledger = ledger_parsed(mint_auth=None, freeze_auth=None)

        self.assertEqual(comparable_pairs(claim, ledger), 0)
        findings = compare(claim, ledger, "mint1", "X")
        verdict, reason = verdict_of(findings, claim, ledger)
        self.assertEqual(verdict, "inconclusive")
        self.assertIn("Null is not a match", reason)

    def test_one_comparable_field_is_enough_to_conclude(self):
        """Mint null on both sides but freeze comparable: one real match is
        enough to earn 'consistent', because the freeze field was compared."""
        claim = {"source": "coingecko:/onchain/tokens/info",
                 "mint_authority": None, "freeze_authority": False}
        ledger = ledger_parsed(mint_auth=None, freeze_auth=None)
        self.assertEqual(comparable_pairs(claim, ledger), 1)
        findings = compare(claim, ledger, "mint1", "X")
        verdict, _ = verdict_of(findings, claim, ledger)
        self.assertEqual(verdict, "consistent")


class TestDisagreementFindings(unittest.TestCase):
    """A real disagreement must be critical and must name both planes."""

    def test_index_says_no_authority_but_ledger_has_one(self):
        claim = extract_claim(info_payload(mint_auth="no", freeze_auth="no"))
        ledger = ledger_parsed(mint_auth="LiveKeyAfterRenounce", freeze_auth=None)
        findings = compare(claim, ledger, "mint1", "SYN")

        rules = {f["rule"] for f in findings}
        self.assertIn("audit.mint_authority_optimistic", rules)

        f = next(f for f in findings if f["rule"] == "audit.mint_authority_optimistic")
        self.assertEqual(f["severity"], "critical")
        self.assertIn("CoinGecko", f["headline"])
        self.assertIn("ledger", f["headline"])
        self.assertEqual(f["claim"], "coingecko:/onchain/tokens/info")
        self.assertEqual(f["ledger"], "solana:getAccountInfo")
        self.assertEqual(f["owner"], "groundtruth",
                         "labels we compute must be attributed to us, not to CoinGecko")

        verdict, _ = verdict_of(findings, claim, ledger)
        self.assertEqual(verdict, "do not trade")

    def test_freeze_disagreement_is_critical(self):
        claim = extract_claim(info_payload(mint_auth="no", freeze_auth="no"))
        ledger = ledger_parsed(mint_auth=None, freeze_auth="FreezeKeyLive")
        findings = compare(claim, ledger, "mint1", "SYN")
        rules = {f["rule"] for f in findings}
        self.assertIn("audit.freeze_authority_optimistic", rules)
        self.assertEqual(verdict_of(findings, claim, ledger)[0], "do not trade")

    def test_safe_direction_disagreement_is_not_critical(self):
        """Index says authority live, ledger says revoked. Index is merely stale
        and overcautious — this must not be a 'do not trade'."""
        claim = extract_claim(info_payload(mint_auth="yes", freeze_auth="yes"))
        ledger = ledger_parsed(mint_auth=None, freeze_auth=None)
        findings = compare(claim, ledger, "mint1", "SYN")
        rules = {f["rule"] for f in findings}
        self.assertIn("audit.mint_authority_pessimistic", rules)
        severities = {f["severity"] for f in findings
                      if f["rule"].startswith("audit.mint_authority")
                      or f["rule"].startswith("audit.freeze_authority")}
        self.assertNotIn("critical", severities)
        self.assertNotEqual(verdict_of(findings, claim, ledger)[0], "do not trade")

    def test_agreement_produces_no_authority_findings(self):
        claim = extract_claim(info_payload(mint_auth="no", freeze_auth="no"))
        ledger = ledger_parsed(mint_auth=None, freeze_auth=None)
        findings = compare(claim, ledger, "mint1", "SYN")
        authority_rules = [f["rule"] for f in findings
                           if "mint_authority" in f["rule"] or "freeze_authority" in f["rule"]]
        self.assertEqual(authority_rules, [],
                         "agreement must be silent, not a finding that says 'all fine'")


class TestToken2022(unittest.TestCase):
    def test_token2022_is_disclosed_not_assumed_safe(self):
        claim = extract_claim(info_payload())
        ledger = extract_ledger({
            "parsed": True, "mint_authority": None, "freeze_authority": None,
            "supply_ui": 1.0, "decimals": 0,
            "owner_program": "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb",
        })
        findings = compare(claim, ledger, "mint1", "SYN")
        rules = {f["rule"] for f in findings}
        self.assertIn("audit.token2022_extensions", rules)

    def test_benign_extensions_are_info_not_critical(self):
        """metadataPointer + tokenMetadata are on virtually every pump.fun
        Token-2022 mint. They must not raise the verdict."""
        from src.solana_rpc import SolanaRpc
        ext = SolanaRpc.parse_extensions([
            {"extension": "metadataPointer", "state": {"authority": None}},
            {"extension": "tokenMetadata", "state": {"name": "X", "symbol": "X"}},
        ])
        claim = extract_claim(info_payload(mint_auth="no", freeze_auth="no"))
        ledger = extract_ledger({
            "parsed": True, "mint_authority": None, "freeze_authority": None,
            "supply_ui": 1.0, "decimals": 0,
            "owner_program": "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb",
            "extensions": ext,
        })
        findings = compare(claim, ledger, "mint1", "SYN")
        self.assertFalse([f for f in findings if f["severity"] == "critical"])
        f = next(f for f in findings if f["rule"] == "audit.token2022_extensions")
        self.assertEqual(f["severity"], "info")
        self.assertIn("inspected and found benign", f["headline"])

    def test_transfer_hook_is_critical_even_with_authorities_revoked(self):
        """The whole reason Token-2022 inspection exists: both authorities can
        be revoked and the token still cannot be sold."""
        from src.solana_rpc import SolanaRpc
        ext = SolanaRpc.parse_extensions([
            {"extension": "transferHook",
             "state": {"programId": "HookProgram111", "authority": "Auth111"}},
        ])
        claim = extract_claim(info_payload(mint_auth="no", freeze_auth="no"))
        ledger = extract_ledger({
            "parsed": True, "mint_authority": None, "freeze_authority": None,
            "supply_ui": 1.0, "decimals": 0,
            "owner_program": "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb",
            "extensions": ext,
        })
        findings = compare(claim, ledger, "mint1", "SYN")
        crit = [f for f in findings if f["severity"] == "critical"]
        self.assertTrue(crit, "a transfer hook must be critical")
        self.assertEqual(crit[0]["rule"], "audit.token2022_transfer_hook")
        self.assertEqual(crit[0]["evidence"]["state"]["programId"], "HookProgram111")
        self.assertEqual(verdict_of(findings, claim, ledger)[0], "do not trade")

    def test_permanent_delegate_is_critical(self):
        from src.solana_rpc import SolanaRpc
        ext = SolanaRpc.parse_extensions([
            {"extension": "permanentDelegate", "state": {"delegate": "BadActor111"}},
        ])
        claim = extract_claim(info_payload(mint_auth="no", freeze_auth="no"))
        ledger = extract_ledger({
            "parsed": True, "mint_authority": None, "freeze_authority": None,
            "supply_ui": 1.0, "decimals": 0,
            "owner_program": "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb",
            "extensions": ext,
        })
        findings = compare(claim, ledger, "mint1", "SYN")
        self.assertIn("audit.token2022_permanent_delegate", {f["rule"] for f in findings})
        self.assertEqual(verdict_of(findings, claim, ledger)[0], "do not trade")

    def test_unknown_extension_is_not_assumed_benign(self):
        from src.solana_rpc import SolanaRpc
        ext = SolanaRpc.parse_extensions([
            {"extension": "someFutureDanger", "state": {"x": 1}},
        ])
        claim = extract_claim(info_payload())
        ledger = extract_ledger({
            "parsed": True, "mint_authority": None, "freeze_authority": None,
            "supply_ui": 1.0, "decimals": 0,
            "owner_program": "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb",
            "extensions": ext,
        })
        findings = compare(claim, ledger, "mint1", "SYN")
        f = next(f for f in findings if f["rule"] == "audit.token2022_unknown_extension")
        self.assertEqual(f["severity"], "medium")
        self.assertIn("someFutureDanger", f["headline"])

    def test_unparsed_ledger_is_disclosed(self):
        ledger = extract_ledger({"parsed": False, "owner_program": "SomeProgram"})
        claim = extract_claim(info_payload())
        findings = compare(claim, ledger, "mint1", "SYN")
        self.assertIn("audit.ledger_unreadable", {f["rule"] for f in findings})


class TestRenderingHonesty(unittest.TestCase):
    """The brief is what a human reads. It must not round 'unknown' to 'fine'."""

    def test_brief_shows_inconclusive_separately(self):
        rep = {
            "mint": "m1", "symbol": "SYN", "verdict": "inconclusive",
            "verdict_reason": "The aggregator's claim could not be read",
            "findings": [], "claim": CLAIM_DOWN, "ledger": LEDGER_OK,
        }
        out = render_brief([rep], "test")
        self.assertIn("inconclusive", out)
        self.assertNotIn("consistent", out)

    def test_brief_carries_attribution(self):
        rep = {"mint": "m1", "symbol": "SYN", "verdict": "consistent",
               "verdict_reason": "", "findings": [], "claim": CLAIM_OK,
               "ledger": LEDGER_OK}
        out = render_brief([rep], "test")
        self.assertIn("GeckoTerminal", out)
        self.assertIn("Powered by Coingecko API", out)
        self.assertIn("groundtruth, not fields returned by CoinGecko", out)

    def test_memo_names_both_planes_and_ownership(self):
        rep = {
            "mint": "m1", "symbol": "SYN", "verdict": "do not trade",
            "verdict_reason": "index says no authority, ledger says live",
            "claim": extract_claim(info_payload(mint_auth="no")),
            "ledger": ledger_parsed(mint_auth="LiveKey"),
            "findings": compare(extract_claim(info_payload(mint_auth="no")),
                                ledger_parsed(mint_auth="LiveKey"), "m1", "SYN"),
        }
        out = render_memo(rep)
        self.assertIn("CoinGecko claim", out)
        self.assertIn("Solana ledger", out)
        self.assertIn("not a CoinGecko field", out)
        self.assertIn("GeckoTerminal", out)


class TestSeedFallbackLabelling(unittest.TestCase):
    def test_seed_mode_is_never_labelled_live(self):
        from src.agent import discover
        from src.coingecko import CoinGecko

        class DeadCG(CoinGecko):
            def new_pools(self, network=None, page=1):
                from src.coingecko import ApiError
                raise ApiError(429, "/onchain/networks/solana/new_pools", "rate limited")

        cands, mode, gaps = discover(DeadCG(), limit=2, mode="auto")
        self.assertEqual(mode, "seed:fallback")
        self.assertTrue(gaps, "a fallback must record why it happened")
        self.assertNotIn("live", mode)


if __name__ == "__main__":
    unittest.main(verbosity=2)
