import unittest
from urllib.parse import unquote
from unittest.mock import patch

import crypto_monitor as cm


USER_CONTRACT = "0xb1110919016846972056ab995054d65560d5f05e"


class RoutingTests(unittest.TestCase):
    def test_contract_input_respects_binance_when_binance_is_selected(self) -> None:
        self.assertEqual(cm.resolve_source("Binance", USER_CONTRACT), "Binance")

    def test_auto_contract_uses_dex_not_coingecko(self) -> None:
        self.assertEqual(cm.resolve_source("Auto", USER_CONTRACT), "DEX")

    def test_symbol_hint_is_used_for_cex_contract_input(self) -> None:
        text = "$MEGA 0x28b7e77f82b25b95953825f1e3ea0e36c1c29861"
        self.assertEqual(cm.normalize_cex_identifier(text), "MEGAUSDT")

    def test_compact_text_truncates_after_ten_chars(self) -> None:
        self.assertEqual(cm.compact_text("ABCDEFGHIJKL"), "ABCDEFGHIJ...")
        self.assertEqual(cm.compact_text("BILLUSDT"), "BILLUSDT")

    def test_compact_middle_preserves_ends(self) -> None:
        text = "A" * 50 + "B" * 50
        compact = cm.compact_middle(text, 30)
        self.assertTrue(compact.startswith("A" * 12))
        self.assertTrue(compact.endswith("B" * 12))
        self.assertIn("...", compact)

    def test_compact_position_keeps_bottom_right_anchor(self) -> None:
        x, y = cm.anchored_compact_position(
            old_x=1360,
            old_y=620,
            old_width=620,
            old_height=540,
            new_width=300,
            new_height=260,
            screen_width=2000,
            screen_height=1200,
        )
        self.assertEqual((x, y), (1680, 900))

    def test_compact_position_keeps_top_left_anchor(self) -> None:
        x, y = cm.anchored_compact_position(
            old_x=40,
            old_y=50,
            old_width=620,
            old_height=540,
            new_width=300,
            new_height=260,
            screen_width=2000,
            screen_height=1200,
        )
        self.assertEqual((x, y), (40, 50))

    def test_theme_names_normalize(self) -> None:
        self.assertEqual(cm.normalize_theme("白色"), "light")
        self.assertEqual(cm.normalize_theme("黑色"), "dark")
        self.assertEqual(cm.normalize_theme("白"), "dark")
        self.assertEqual(cm.normalize_theme("unknown"), "dark")

    def test_alias_roundtrips_in_config(self) -> None:
        spec = cm.TokenSpec(uid="x", source="DEX", identifier=USER_CONTRACT, alias="BILL")
        restored = cm.TokenSpec.from_config(spec.to_config())
        self.assertEqual(restored.alias, "BILL")

    def test_long_plain_contract_autodetects_as_dex(self) -> None:
        solana_mint = "So11111111111111111111111111111111111111112"
        self.assertEqual(cm.resolve_source("Auto", solana_mint), "DEX")

    def test_okx_pair_still_routes_to_okx(self) -> None:
        self.assertEqual(cm.resolve_source("Auto", "PEPE-USDT"), "OKX")

    def test_okx_swap_routes_to_okx_perp(self) -> None:
        self.assertEqual(cm.resolve_source("Auto", "BILL-USDT-SWAP"), "OKX Perp")

    def test_okx_swap_identifier_is_normalized(self) -> None:
        self.assertEqual(cm.normalize_okx_swap_inst_id("BILLUSDT"), "BILL-USDT-SWAP")

    def test_binance_falls_back_to_perp(self) -> None:
        spec = cm.TokenSpec(uid="bill", source="Binance", identifier="BILLUSDT")
        old_spot = cm.fetch_binance
        old_perp = cm.fetch_binance_perp

        def fake_spot(identifier: str) -> cm.Quote:
            raise RuntimeError("spot missing")

        def fake_perp(identifier: str) -> cm.Quote:
            return cm.Quote("Binance Perp", "BILLUSDT", 0.1, 1.2, 123.0, symbol="BILLUSDT")

        try:
            cm.fetch_binance = fake_spot
            cm.fetch_binance_perp = fake_perp
            quote = cm.fetch_quote(spec)
        finally:
            cm.fetch_binance = old_spot
            cm.fetch_binance_perp = old_perp

        self.assertEqual(quote.source, "Binance Perp")


class CoinGeckoTests(unittest.TestCase):
    def test_public_mode_splits_contract_queries(self) -> None:
        old_request_json = cm.request_json
        calls: list[str] = []

        def fake_request_json(url: str, timeout: int = 12) -> dict:
            contract = url.split("contract_addresses=", 1)[1].split("&", 1)[0]
            calls.append(contract)
            return {contract.lower(): {"usd": 1.0}}

        try:
            with patch.dict("os.environ", {}, clear=True):
                cm.request_json = fake_request_json
                rows = cm.query_coingecko_contracts("ethereum", ["0xaaa", "0xbbb"])
        finally:
            cm.request_json = old_request_json

        self.assertEqual(calls, ["0xaaa", "0xbbb"])
        self.assertEqual(set(rows), {"0xaaa", "0xbbb"})

    def test_auto_platform_scans_until_contract_is_found(self) -> None:
        old_request_json = cm.request_json
        old_platforms = cm.COINGECKO_AUTO_PLATFORMS
        cm.CONTRACT_PLATFORM_CACHE.clear()
        cm.COINGECKO_AUTO_PLATFORMS = ("ethereum", "binance-smart-chain")
        calls: list[str] = []

        def fake_request_json(url: str, timeout: int = 12) -> dict:
            platform = unquote(url.split("/simple/token_price/", 1)[1].split("?", 1)[0])
            calls.append(platform)
            if platform == "binance-smart-chain":
                return {
                    USER_CONTRACT: {
                        "usd": 0.123,
                        "usd_24h_change": -4.5,
                        "last_updated_at": 1778388000,
                    }
                }
            return {}

        try:
            cm.request_json = fake_request_json
            quote = cm.fetch_coingecko(USER_CONTRACT, "auto")
        finally:
            cm.request_json = old_request_json
            cm.COINGECKO_AUTO_PLATFORMS = old_platforms
            cm.CONTRACT_PLATFORM_CACHE.clear()

        self.assertEqual(calls, ["ethereum", "binance-smart-chain"])
        self.assertEqual(quote.source, "CoinGecko")
        self.assertEqual(quote.platform, "binance-smart-chain")
        self.assertAlmostEqual(quote.price, 0.123)


class DexScreenerTests(unittest.TestCase):
    def test_best_pair_uses_liquidity(self) -> None:
        contract = "0xabc"
        pair = cm.choose_best_dex_pair(
            contract,
            [
                {
                    "baseToken": {"address": contract, "symbol": "ABC"},
                    "priceUsd": "0.01",
                    "liquidity": {"usd": 10},
                },
                {
                    "baseToken": {"address": contract, "symbol": "ABC"},
                    "priceUsd": "0.02",
                    "liquidity": {"usd": 500},
                },
            ],
        )
        self.assertEqual(pair["priceUsd"], "0.02")


class TrayTests(unittest.TestCase):
    def test_anchored_bottom_right_keeps_edges(self) -> None:
        self.assertEqual(
            cm.anchored_compact_position(1360, 620, 620, 540, 300, 260, 2000, 1200),
            (1680, 900),
        )


if __name__ == "__main__":
    unittest.main()
