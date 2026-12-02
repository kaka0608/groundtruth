"""Tests — runnable with plain `python3 -m unittest discover tests`.

No pytest dependency on purpose: a judge cloning this repo should be able to run
the suite with the standard library alone.

The tests that matter are the discrimination ones. A risk engine whose every
verdict is green is untested; these fixtures assert that identical on-chain
flags produce *different* verdicts when scale differs.
"""
from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import risk  # noqa: E402


def chain(**kw):
    base = {
        "exists": True, "parsed": True,
        "owner_program": "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
        "decimals": 9, "supply_ui": 1_000_000.0,
        "mint_authority": None, "freeze_authority": None,
        "is_initialized": True,
    }
    base.update(kw)
    return base


def market(**kw):
    base = {"liquidity_usd": 50_000.0, "price_usd": 0.01, "fdv_usd": 10_000.0}
    base.update(kw)
    return base


def holders(count=20):
    return {"count": count, "accounts": []}


class TestIssuerClassification(unittest.TestCase):
    """The central design claim: the same flag means opposite things."""

    def test_thin_token_with_live_mint_is_critical(self):
        ch = chain(supply_ui=1_000_000.0, mint_authority="RugKey111")
        mk = market(liquidity_usd=5_000.0)
        v = risk.audit("mint_thin", mk, ch, holders(3))
        self.assertEqual(v.chain["issuer_class"], "emerging")
        self.assertTrue(v.blocked(), "thin token with live mint must be blocked")
        self.assertEqual(v.worst(), risk.CRITICAL)

    def test_deep_asset_with_live_mint_is_not_critical(self):
        ch = chain(supply_ui=8_000_000_000.0, mint_authority="IssuerKey111")
        mk = market(liquidity_usd=50_000_000.0)
        v = risk.audit("mint_deep", mk, ch, holders(20))
        self.assertEqual(v.chain["issuer_class"], "established")
        self.assertFalse(v.blocked(), "a governed issuer must not be called a rug")
        self.assertNotEqual(v.worst(), risk.CRITICAL)

    def test_same_flag_two_verdicts(self):
        """Identical mint_authority value, opposite verdicts, differing only in scale."""
        auth = "SamKey1111111111111111111111111111111111111"
        thin = risk.audit("a", market(liquidity_usd=1_000.0),
                          chain(supply_ui=1_000.0, mint_authority=auth), holders(2))
        deep = risk.audit("b", market(liquidity_usd=20_000_000.0),
                          chain(supply_ui=500_000_000.0, mint_authority=auth), holders(20))
        self.assertTrue(thin.blocked())
        self.assertFalse(deep.blocked())


class TestAuthorityChecks(unittest.TestCase):

    def test_revoked_authorities_are_info(self):
        f = risk.check_mint_authority("m", chain(mint_authority=None))
        self.assertEqual(f.severity, risk.INFO)

    def test_live_freeze_on_thin_is_high(self):
        f = risk.check_freeze_authority(chain(freeze_authority="Frz111"), "emerging")
        self.assertEqual(f.severity, risk.HIGH)

    def test_live_freeze_on_established_is_low(self):
        f = risk.check_freeze_authority(chain(freeze_authority="Frz111"), "established")
        self.assertEqual(f.severity, risk.LOW)

    def test_missing_mint_account_is_critical(self):
        f = risk.check_mint_authority("m", {"exists": False})
        self.assertEqual(f.severity, risk.CRITICAL)


class TestLiquidity(unittest.TestCase):

    def test_unknown_liquidity_is_not_high(self):
        """A rate limit must not be reported as 'no liquidity'."""
        f = risk.check_liquidity({"liquidity_usd": None})
        self.assertEqual(f.severity, risk.LOW)
        self.assertEqual(f.rule, "liquidity.unavailable")

    def test_zero_liquidity_is_high(self):
        f = risk.check_liquidity({"liquidity_usd": 0})
        self.assertEqual(f.severity, risk.HIGH)
        self.assertEqual(f.rule, "liquidity.none")

    def test_thin_liquidity_scales(self):
        self.assertEqual(risk.check_liquidity({"liquidity_usd": 5_000}).severity, risk.HIGH)
        self.assertEqual(risk.check_liquidity({"liquidity_usd": 30_000}).severity, risk.MEDIUM)
        self.assertEqual(risk.check_liquidity({"liquidity_usd": 500_000}).severity, risk.INFO)


class TestDisagreement(unittest.TestCase):

    def test_liquidity_plus_live_mint_is_critical(self):
        findings = risk.check_plane_disagreement(
            market(liquidity_usd=100_000.0),
            chain(mint_authority="Rug111"),
        )
        rules = [f.rule for f in findings]
        self.assertIn("plane.mint_vs_liquidity", rules)
        crit = [f for f in findings if f.rule == "plane.mint_vs_liquidity"][0]
        self.assertEqual(crit.severity, risk.CRITICAL)

    def test_no_disagreement_when_clean(self):
        findings = risk.check_plane_disagreement(
            market(liquidity_usd=100_000.0, fdv_usd=10_000.0, price_usd=0.01),
            chain(mint_authority=None, freeze_authority=None, supply_ui=1_000_000.0),
        )
        self.assertEqual(findings, [])


class TestSupplyAnomaly(unittest.TestCase):

    def test_zero_supply_with_price_is_explained_not_flagged(self):
        f = risk.check_supply_anomaly({"price_usd": 72.0, "liquidity_usd": 1e9},
                                      chain(supply_ui=0.0))
        self.assertIsNotNone(f)
        self.assertEqual(f.severity, risk.INFO)


class TestTraceability(unittest.TestCase):
    """Every finding must carry provenance, or the product's core claim is false."""

    def test_every_finding_has_source_and_rule(self):
        ch = chain(mint_authority="Rug111", freeze_authority="Frz111", supply_ui=1_000.0)
        v = risk.audit("m", market(liquidity_usd=2_000.0), ch, holders(3))
        self.assertGreater(len(v.findings), 0)
        for f in v.findings:
            self.assertTrue(f.rule, f"finding without rule: {f.headline}")
            self.assertTrue(f.source, f"finding without source: {f.headline}")
            self.assertTrue(f.detail, f"finding without detail: {f.headline}")

    def test_findings_sorted_by_severity(self):
        ch = chain(mint_authority="Rug111", freeze_authority="Frz111", supply_ui=1_000.0)
        v = risk.audit("m", market(liquidity_usd=2_000.0), ch, holders(3))
        order = [risk.SEVERITY_ORDER[f.severity] for f in v.sorted_findings()]
        self.assertEqual(order, sorted(order))

    def test_disclosure_gaps_named_when_data_missing(self):
        v = risk.audit("m", {"liquidity_usd": None, "price_usd": None, "fdv_usd": None},
                       {"exists": True, "parsed": False}, {"count": 0, "accounts": []})
        self.assertGreater(len(v.disclosure_gaps), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
