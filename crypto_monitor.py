import json
import math
import os
import queue
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageDraw
import pystray


APP_NAME = "Crypto Mini Monitor"
APP_DIR = Path(os.getenv("APPDATA", Path.home())) / "CryptoMiniMonitor"
CONFIG_PATH = APP_DIR / "config.json"
COINGECKO_PUBLIC_MIN_SECONDS = 60
COINGECKO_PRO_MIN_SECONDS = 20

THEMES = {
    "dark": {
        "BG": "#101317",
        "PANEL": "#171c22",
        "PANEL_2": "#202832",
        "TEXT": "#edf2f7",
        "MUTED": "#8d99a6",
        "LINE": "#2d3744",
        "ACCENT": "#4da3ff",
        "GREEN": "#43d18d",
        "RED": "#ff6670",
        "YELLOW": "#f7c948",
        "LOCK_BG": "#253326",
        "DELETE_BG": "#21171a",
        "GREEN_FILL": "#123429",
        "RED_FILL": "#371d23",
        "GREEN_DOT": "#1d4738",
        "RED_DOT": "#4a2830",
    },
    "light": {
        "BG": "#f4f7fb",
        "PANEL": "#ffffff",
        "PANEL_2": "#e8edf4",
        "TEXT": "#152033",
        "MUTED": "#617086",
        "LINE": "#d7dee8",
        "ACCENT": "#246bfe",
        "GREEN": "#0a9f63",
        "RED": "#df3f4b",
        "YELLOW": "#f4bf45",
        "LOCK_BG": "#dff4e8",
        "DELETE_BG": "#fdebee",
        "GREEN_FILL": "#dff6eb",
        "RED_FILL": "#fde4e7",
        "GREEN_DOT": "#bfe9d3",
        "RED_DOT": "#f6c2c8",
    },
}

THEME_NAMES = {"黑色": "dark", "白色": "light", "dark": "dark", "light": "light"}

BG = THEMES["dark"]["BG"]
PANEL = THEMES["dark"]["PANEL"]
PANEL_2 = THEMES["dark"]["PANEL_2"]
TEXT = THEMES["dark"]["TEXT"]
MUTED = THEMES["dark"]["MUTED"]
LINE = THEMES["dark"]["LINE"]
ACCENT = THEMES["dark"]["ACCENT"]
GREEN = THEMES["dark"]["GREEN"]
RED = THEMES["dark"]["RED"]
YELLOW = THEMES["dark"]["YELLOW"]
LOCK_BG = THEMES["dark"]["LOCK_BG"]
DELETE_BG = THEMES["dark"]["DELETE_BG"]
GREEN_FILL = THEMES["dark"]["GREEN_FILL"]
RED_FILL = THEMES["dark"]["RED_FILL"]
GREEN_DOT = THEMES["dark"]["GREEN_DOT"]
RED_DOT = THEMES["dark"]["RED_DOT"]

SOURCES = ("Auto", "DEX", "Binance", "Binance Perp", "OKX", "OKX Perp", "CoinGecko")
CHAIN_OPTIONS = (
    "auto",
    "ethereum",
    "megaeth",
    "binance-smart-chain",
    "bsc",
    "polygon-pos",
    "polygon",
    "arbitrum-one",
    "arbitrum",
    "optimistic-ethereum",
    "optimism",
    "base",
    "solana",
    "avalanche",
    "fantom",
    "cronos",
)
COINGECKO_AUTO_PLATFORMS = tuple(platform for platform in CHAIN_OPTIONS if platform != "auto")
CONTRACT_PLATFORM_CACHE: dict[str, str] = {}
DEXSCREENER_CHAIN_MAP = {
    "ethereum": "ethereum",
    "megaeth": "megaeth",
    "binance-smart-chain": "bsc",
    "bsc": "bsc",
    "polygon-pos": "polygon",
    "polygon": "polygon",
    "arbitrum-one": "arbitrum",
    "arbitrum": "arbitrum",
    "optimistic-ethereum": "optimism",
    "optimism": "optimism",
    "base": "base",
    "solana": "solana",
    "avalanche": "avalanche",
    "fantom": "fantom",
    "cronos": "cronos",
}


@dataclass
class TokenSpec:
    uid: str
    source: str
    identifier: str
    alias: str = ""
    platform: str = "auto"
    history: list[float] = field(default_factory=list)
    price: float | None = None
    change_pct: float | None = None
    status: str = "等待启动"
    resolved_source: str = ""
    resolved_platform: str = ""
    resolved_symbol: str = ""
    updated_at: float | None = None
    pending_delete: bool = False
    low: float | None = None
    high: float | None = None
    zone: str = ""
    failed: bool = False
    stale: bool = False
    failures: int = 0
    retry_at: float = 0.0

    def check_alert(self) -> str:
        """Re-arm after the price leaves a breached zone."""
        if self.stale or self.price is None:
            return ""
        zone = ""
        if self.low is not None and self.price <= self.low:
            zone = "下限"
        elif self.high is not None and self.price >= self.high:
            zone = "上限"
        previous, self.zone = self.zone, zone
        return zone if zone != previous else ""

    def is_stale(self, now: float, interval: int) -> bool:
        if self.failed:
            return True
        if self.updated_at is None:
            return False
        # CoinGecko may cache its response for more than one minute.
        floor = 180 if self.resolved_source == "CoinGecko" else 30
        return now - self.updated_at > max(floor, 3 * interval)

    def to_config(self) -> dict:
        return {
            "uid": self.uid,
            "source": self.source,
            "identifier": self.identifier,
            "alias": self.alias,
            "platform": self.platform,
            "low": self.low,
            "high": self.high,
        }

    @classmethod
    def from_config(cls, data: dict) -> "TokenSpec":
        source = data.get("source", "CoinGecko")
        identifier = data.get("identifier", "")
        alias = data.get("alias", "")
        platform = data.get("platform", "auto") or "auto"
        uid = data.get("uid") or make_uid(source, identifier, platform)
        low, high = parse_limits(data.get("low"), data.get("high"))
        return cls(uid=uid, source=source, identifier=identifier, alias=alias, platform=platform,
                   low=low, high=high)


def parse_limits(low, high) -> tuple[float | None, float | None]:
    def number(value):
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            raise ValueError("请输入有效的价格")
        value = float(value)
        if not math.isfinite(value) or value <= 0:
            raise ValueError("价格必须为有限正数")
        return value

    low, high = number(low), number(high)
    if low is not None and high is not None and low >= high:
        raise ValueError("下限必须小于上限")
    return low, high


def read_settings(data: dict) -> tuple[int, int, str, list[TokenSpec]]:
    if not isinstance(data, dict) or not isinstance(data.get("tokens"), list) or len(data["tokens"]) > 10:
        raise ValueError("配置应包含最多 10 个监控项")
    interval, opacity = data.get("interval", 15), data.get("opacity", 84)
    theme = data.get("theme", "dark")
    if type(interval) is not int or not 1 <= interval <= 120:
        raise ValueError("刷新间隔应为 1 到 120 秒")
    if type(opacity) is not int or not 35 <= opacity <= 100 or theme not in ("dark", "light"):
        raise ValueError("无效的透明度或主题")
    tokens = []
    for item in data["tokens"]:
        if not isinstance(item, dict) or item.get("source", "CoinGecko") not in SOURCES:
            raise ValueError("未知行情来源")
        for key in ("identifier", "alias", "platform"):
            value = item.get(key, "")
            if not isinstance(value, str) or len(value) > 512 or not value.isprintable():
                raise ValueError("监控项格式错误")
        if not item.get("identifier", "").strip():
            raise ValueError("缺少合约地址或交易对")
        spec = TokenSpec.from_config({**item, "uid": None})
        if any(other.uid == spec.uid for other in tokens):
            raise ValueError("配置含重复的监控项")
        tokens.append(spec)
    return interval, opacity, theme, tokens


class LimitDialog(simpledialog.Dialog):
    def __init__(self, parent, spec):
        self.spec = spec
        super().__init__(parent, "价格预警")

    def body(self, master):
        ttk.Label(master, text="按当前交易对的报价单位填写，留空关闭对应预警。").grid(
            row=0, columnspan=2, padx=12, pady=8)
        self.fields = []
        for i, (label, value) in enumerate([("下限 ≤", self.spec.low), ("上限 ≥", self.spec.high)], 1):
            ttk.Label(master, text=label).grid(row=i, column=0, padx=8)
            entry = ttk.Entry(master, width=28)
            entry.grid(row=i, column=1, padx=8, pady=6)
            if value is not None:
                entry.insert(0, str(value))
            self.fields.append(entry)
        return self.fields[0]

    def validate(self):
        try:
            self.result = parse_limits(*(entry.get() for entry in self.fields))
            return True
        except (ValueError, OverflowError):
            messagebox.showwarning(APP_NAME, "请输入正数，且下限必须小于上限。", parent=self)
            return False


@dataclass
class Quote:
    source: str
    label: str
    price: float
    change_pct: float | None
    updated_at: float
    platform: str = ""
    symbol: str = ""


def make_uid(source: str, identifier: str, platform: str) -> str:
    raw = f"{source}:{platform}:{identifier}".strip().lower()
    raw = re.sub(r"[^a-z0-9:_\-.]", "-", raw)
    return raw[:120]


def looks_like_contract(identifier: str) -> bool:
    return extract_contract(identifier) is not None


def extract_contract(identifier: str) -> str | None:
    text = identifier.strip()
    if not text:
        return None
    if ":" in text:
        _platform, contract = text.split(":", 1)
        text = contract.strip()
    match = re.search(r"0x[a-fA-F0-9]{40}", text)
    if match:
        return match.group(0)
    match = re.search(r"\b[1-9A-HJ-NP-Za-km-z]{32,44}\b", text)
    if match:
        return match.group(0)
    return None


def extract_symbol_hint(identifier: str) -> str:
    text = identifier.strip()
    contract = extract_contract(text)
    if contract:
        text = text.replace(contract, " ")
    if ":" in text:
        text = text.split(":", 1)[1]
    dollar = re.search(r"\$([A-Za-z][A-Za-z0-9]{1,15})", text)
    if dollar:
        return dollar.group(1).upper()
    pair = re.search(r"\b([A-Za-z0-9]{2,20})\s*[-/]\s*(USDT|USDC|USD|BTC|ETH)\b", text, re.I)
    if pair:
        return f"{pair.group(1)}{pair.group(2)}".upper()
    plain = re.search(r"\b([A-Za-z][A-Za-z0-9]{1,15})\b", text)
    if plain:
        return plain.group(1).upper()
    return ""


def normalize_cex_identifier(identifier: str, default_quote: str = "USDT") -> str:
    symbol_hint = extract_symbol_hint(identifier)
    if symbol_hint:
        cleaned = re.sub(r"[^A-Z0-9]", "", symbol_hint.upper())
    else:
        cleaned = re.sub(r"[^A-Z0-9]", "", identifier.upper())
    if cleaned and not any(cleaned.endswith(quote) for quote in ("USDT", "USDC", "USD", "BTC", "ETH")):
        cleaned = f"{cleaned}{default_quote}"
    return cleaned


def normalize_platform(platform: str) -> str:
    return (platform or "auto").strip().lower() or "auto"


def coingecko_contract_batch_limit() -> int:
    if os.getenv("COINGECKO_PRO_API_KEY") or os.getenv("COINGECKO_API_KEY"):
        return 100
    return 1


def request_json(url: str, timeout: int = 12) -> dict:
    headers = {"User-Agent": f"{APP_NAME}/1.0"}
    cg_pro_key = os.getenv("COINGECKO_PRO_API_KEY")
    cg_key = os.getenv("COINGECKO_API_KEY")
    if cg_pro_key and "coingecko.com" in url:
        headers["x-cg-pro-api-key"] = cg_pro_key
        url = url.replace("https://api.coingecko.com/api/v3", "https://pro-api.coingecko.com/api/v3")
    elif cg_key and "coingecko.com" in url:
        headers["x-cg-demo-api-key"] = cg_key

    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        charset = response.headers.get_content_charset() or "utf-8"
        return json.loads(response.read().decode(charset))


def http_error_message(exc: urllib.error.HTTPError) -> str:
    try:
        body = exc.read().decode("utf-8", errors="replace")
        data = json.loads(body)
        if isinstance(data, dict) and data.get("msg"):
            return str(data["msg"])
        if isinstance(data, dict) and data.get("message"):
            return str(data["message"])
        return body[:180] or f"HTTP {exc.code}: {exc.reason}"
    except Exception:
        return f"HTTP {exc.code}: {exc.reason}"


def fetch_binance(identifier: str) -> Quote:
    symbol = normalize_cex_identifier(identifier)
    if not symbol:
        raise ValueError("Binance 需要交易对，例如 BTCUSDT")

    errors: list[str] = []
    for base in ("https://api.binance.com", "https://api1.binance.com", "https://api.binance.us"):
        url = f"{base}/api/v3/ticker/24hr?symbol={urllib.parse.quote(symbol)}"
        try:
            data = request_json(url)
            if "lastPrice" not in data:
                raise ValueError(data.get("msg", "返回数据缺少 lastPrice"))
            return Quote(
                source="Binance",
                label=data.get("symbol", symbol),
                price=float(data["lastPrice"]),
                change_pct=float(data["priceChangePercent"]) if data.get("priceChangePercent") else None,
                updated_at=time.time(),
            )
        except urllib.error.HTTPError as exc:
            errors.append(http_error_message(exc))
        except Exception as exc:
            errors.append(str(exc))

    if any("Invalid symbol" in error or "无效的交易对" in error for error in errors):
        raise RuntimeError(f"Binance 无此现货交易对：{symbol}")
    raise RuntimeError("; ".join(errors[-2:]) or f"Binance 无法获取：{symbol}")


def fetch_binance_perp(identifier: str) -> Quote:
    symbol = normalize_cex_identifier(identifier)
    if not symbol:
        raise ValueError("Binance 永续需要交易对，例如 BTCUSDT")

    url = f"https://fapi.binance.com/fapi/v1/ticker/24hr?symbol={urllib.parse.quote(symbol)}"
    try:
        data = request_json(url)
    except urllib.error.HTTPError as exc:
        msg = http_error_message(exc)
        if "Invalid symbol" in msg or exc.code == 400:
            raise RuntimeError(f"Binance 无此U本位永续合约：{symbol}")
        raise RuntimeError(msg)

    if "lastPrice" not in data:
        raise RuntimeError(data.get("msg", "Binance 永续返回数据缺少 lastPrice"))
    return Quote(
        source="Binance Perp",
        label=data.get("symbol", symbol),
        price=float(data["lastPrice"]),
        change_pct=float(data["priceChangePercent"]) if data.get("priceChangePercent") else None,
        updated_at=time.time(),
        symbol=data.get("symbol", symbol),
    )


def normalize_okx_inst_id(identifier: str) -> str:
    text = normalize_cex_identifier(identifier)
    if "-" in text:
        return text

    for quote in ("USDT", "USDC", "USD", "BTC", "ETH"):
        if text.endswith(quote) and len(text) > len(quote):
            return f"{text[:-len(quote)]}-{quote}"
    return text


def normalize_okx_swap_inst_id(identifier: str) -> str:
    text = identifier.strip().upper()
    if text.endswith("-SWAP"):
        return text
    return f"{normalize_okx_inst_id(identifier)}-SWAP"


def fetch_okx(identifier: str) -> Quote:
    inst_id = normalize_okx_inst_id(identifier)
    if not inst_id:
        raise ValueError("OKX 需要交易对，例如 BTC-USDT")

    url = f"https://www.okx.com/api/v5/market/ticker?instId={urllib.parse.quote(inst_id)}"
    data = request_json(url)
    if data.get("code") != "0" or not data.get("data"):
        msg = data.get("msg") or "OKX 未返回行情"
        if "doesn't exist" in msg or "Instrument ID" in msg:
            raise RuntimeError(f"OKX 无此现货交易对：{inst_id}")
        raise RuntimeError(msg)

    row = data["data"][0]
    price = float(row["last"])
    change_pct = None
    open_24h = float(row.get("open24h") or 0)
    if open_24h > 0:
        change_pct = (price - open_24h) / open_24h * 100

    return Quote(
        source="OKX",
        label=row.get("instId", inst_id),
        price=price,
        change_pct=change_pct,
        updated_at=float(row.get("ts", time.time() * 1000)) / 1000,
        symbol=row.get("instId", inst_id),
    )


def fetch_okx_swap(identifier: str) -> Quote:
    inst_id = normalize_okx_swap_inst_id(identifier)
    if not inst_id:
        raise ValueError("OKX 永续需要交易对，例如 BTC-USDT-SWAP")

    url = f"https://www.okx.com/api/v5/market/ticker?instId={urllib.parse.quote(inst_id)}"
    data = request_json(url)
    if data.get("code") != "0" or not data.get("data"):
        msg = data.get("msg") or "OKX 永续未返回行情"
        if "doesn't exist" in msg or "Instrument ID" in msg:
            raise RuntimeError(f"OKX 无此永续合约：{inst_id}")
        raise RuntimeError(msg)

    row = data["data"][0]
    price = float(row["last"])
    change_pct = None
    open_24h = float(row.get("open24h") or 0)
    if open_24h > 0:
        change_pct = (price - open_24h) / open_24h * 100

    return Quote(
        source="OKX Perp",
        label=row.get("instId", inst_id),
        price=price,
        change_pct=change_pct,
        updated_at=float(row.get("ts", time.time() * 1000)) / 1000,
        symbol=row.get("instId", inst_id),
    )


def split_coingecko_identifier(identifier: str, default_platform: str) -> tuple[str, str]:
    text = identifier.strip()
    if ":" in text:
        platform, contract = text.split(":", 1)
        platform = normalize_platform(platform or default_platform)
        contract = extract_contract(contract) or contract.strip()
        return platform, contract
    return normalize_platform(default_platform), extract_contract(text) or text


def shorten_contract(platform: str, contract: str) -> str:
    if len(contract) > 16:
        return f"{platform}:{contract[:6]}...{contract[-4:]}"
    return f"{platform}:{contract}"


def query_coingecko_contracts(platform_id: str, contracts: list[str]) -> dict[str, dict]:
    limit = coingecko_contract_batch_limit()
    if len(contracts) > limit:
        merged: dict[str, dict] = {}
        for index in range(0, len(contracts), limit):
            merged.update(query_coingecko_contracts(platform_id, contracts[index : index + limit]))
        return merged

    params = urllib.parse.urlencode(
        {
            "contract_addresses": ",".join(contracts),
            "vs_currencies": "usd",
            "include_24hr_change": "true",
            "include_last_updated_at": "true",
            "precision": "full",
        },
        safe=",",
    )
    url = f"https://api.coingecko.com/api/v3/simple/token_price/{urllib.parse.quote(platform_id)}?{params}"
    data = request_json(url, timeout=15)
    if not data:
        return {}

    return {key.lower(): value for key, value in data.items() if isinstance(value, dict)}


def query_coingecko_contract(platform_id: str, contract: str) -> dict | None:
    return query_coingecko_contracts(platform_id, [contract]).get(contract.lower())


def dexscreener_chain(platform: str) -> str:
    platform = normalize_platform(platform)
    return DEXSCREENER_CHAIN_MAP.get(platform, platform)


def pair_liquidity(pair: dict) -> float:
    liquidity = pair.get("liquidity") or {}
    value = liquidity.get("usd") or 0
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def pair_volume(pair: dict) -> float:
    volume = pair.get("volume") or {}
    value = volume.get("h24") or 0
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def choose_best_dex_pair(contract: str, pairs: list[dict]) -> dict | None:
    contract_lower = contract.lower()
    candidates = [
        pair
        for pair in pairs
        if str((pair.get("baseToken") or {}).get("address", "")).lower() == contract_lower
    ]
    if not candidates:
        candidates = [
            pair
            for pair in pairs
            if str((pair.get("quoteToken") or {}).get("address", "")).lower() == contract_lower
        ]
    if not candidates:
        return None
    return max(candidates, key=lambda pair: (pair_liquidity(pair), pair_volume(pair)))


def query_dexscreener_pairs(platform: str, contracts: list[str]) -> dict[str, dict]:
    contracts = [contract for contract in contracts if contract]
    if not contracts:
        return {}

    platform = normalize_platform(platform)
    address_part = ",".join(contracts)
    if platform == "auto":
        url = f"https://api.dexscreener.com/latest/dex/tokens/{urllib.parse.quote(address_part, safe=',')}"
        data = request_json(url, timeout=15)
        pairs = data.get("pairs") or []
    else:
        chain_id = dexscreener_chain(platform)
        url = f"https://api.dexscreener.com/tokens/v1/{urllib.parse.quote(chain_id)}/{urllib.parse.quote(address_part, safe=',')}"
        data = request_json(url, timeout=15)
        pairs = data if isinstance(data, list) else data.get("pairs", [])

    result: dict[str, dict] = {}
    for contract in contracts:
        pair = choose_best_dex_pair(contract, pairs)
        if pair:
            result[contract.lower()] = pair
    return result


def quote_from_dex_pair(contract: str, pair: dict) -> Quote:
    price = pair.get("priceUsd")
    if price is None:
        raise RuntimeError("DEX 返回数据缺少 USD 价格")
    base_token = pair.get("baseToken") or {}
    symbol = base_token.get("symbol") or ""
    chain_id = pair.get("chainId") or ""
    dex_id = pair.get("dexId") or "DEX"
    change = None
    price_change = pair.get("priceChange") or {}
    if price_change.get("h24") is not None:
        change = float(price_change["h24"])
    return Quote(
        source="DEX",
        label=f"{chain_id}:{symbol or shorten_contract(chain_id, contract)}",
        price=float(price),
        change_pct=change,
        updated_at=time.time(),
        platform=str(chain_id),
        symbol=str(symbol),
    )


def fetch_dexscreener(identifier: str, platform: str) -> Quote:
    platform_id, contract = split_coingecko_identifier(identifier, platform)
    contract = extract_contract(contract) or contract
    if not contract:
        raise ValueError("DEX 需要合约地址，例如 0x... 或 ethereum:0x...")
    rows = query_dexscreener_pairs(platform_id, [contract])
    pair = rows.get(contract.lower())
    if not pair:
        raise RuntimeError("DEX 未找到该合约的交易池")
    return quote_from_dex_pair(contract, pair)


def coingecko_platform_candidates(platform_id: str, contract: str) -> list[str]:
    platform_id = normalize_platform(platform_id)
    if platform_id != "auto":
        return [platform_id]

    contract_key = contract.lower()
    cached = CONTRACT_PLATFORM_CACHE.get(contract_key)
    platforms = list(COINGECKO_AUTO_PLATFORMS)
    if cached and cached in platforms:
        platforms.remove(cached)
        platforms.insert(0, cached)
    return platforms


def fetch_coingecko(identifier: str, platform: str) -> Quote:
    platform_id, contract = split_coingecko_identifier(identifier, platform)
    if not contract:
        raise ValueError("CoinGecko 需要合约地址，例如 ethereum:0x...")

    errors: list[str] = []
    tried: list[str] = []
    for candidate in coingecko_platform_candidates(platform_id, contract):
        tried.append(candidate)
        try:
            row = query_coingecko_contract(candidate, contract)
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                raise RuntimeError("CoinGecko 请求过快（429），请调大刷新秒数或设置 COINGECKO_API_KEY")
            errors.append(f"{candidate}: HTTP {exc.code}")
            continue
        except Exception as exc:
            errors.append(f"{candidate}: {exc}")
            continue

        if not row:
            continue
        if "usd" not in row:
            raise RuntimeError("CoinGecko 返回数据缺少 USD 价格")

        CONTRACT_PLATFORM_CACHE[contract.lower()] = candidate
        return Quote(
            source="CoinGecko",
            label=shorten_contract(candidate, contract),
            price=float(row["usd"]),
            change_pct=float(row["usd_24h_change"]) if row.get("usd_24h_change") is not None else None,
            updated_at=float(row.get("last_updated_at") or time.time()),
            platform=candidate,
        )

    if platform_id == "auto":
        raise RuntimeError(f"CoinGecko 未在自动探测链找到该合约：{', '.join(tried)}")
    suffix = f"；{'; '.join(errors)}" if errors else ""
    raise RuntimeError(f"CoinGecko 未在 {platform_id} 找到该合约{suffix}")


def resolve_source(source: str, identifier: str) -> str:
    text = identifier.strip()
    if source == "CoinGecko":
        return "CoinGecko"
    if source == "DEX":
        return "DEX"
    if source in ("Binance Perp", "OKX Perp"):
        return source
    if source != "Auto":
        return source
    if looks_like_contract(text):
        return "DEX"
    if "-SWAP" in text.upper():
        return "OKX Perp"
    if "-" in text:
        return "OKX"
    return "Binance"


def fetch_quote(spec: TokenSpec) -> Quote:
    source = resolve_source(spec.source, spec.identifier)
    if source == "Binance":
        try:
            return fetch_binance(spec.identifier)
        except Exception as spot_exc:
            try:
                return fetch_binance_perp(spec.identifier)
            except Exception as perp_exc:
                if not extract_contract(spec.identifier):
                    raise RuntimeError(f"{spot_exc}；{perp_exc}")
                pass
            if extract_contract(spec.identifier):
                return fetch_dexscreener(spec.identifier, spec.platform)
            raise
    if source == "Binance Perp":
        return fetch_binance_perp(spec.identifier)
    if source == "OKX":
        try:
            return fetch_okx(spec.identifier)
        except Exception as spot_exc:
            try:
                return fetch_okx_swap(spec.identifier)
            except Exception as perp_exc:
                if not extract_contract(spec.identifier):
                    raise RuntimeError(f"{spot_exc}；{perp_exc}")
                pass
            if extract_contract(spec.identifier):
                return fetch_dexscreener(spec.identifier, spec.platform)
            raise
    if source == "OKX Perp":
        return fetch_okx_swap(spec.identifier)
    if source == "DEX":
        return fetch_dexscreener(spec.identifier, spec.platform)
    if source == "CoinGecko":
        return fetch_coingecko(spec.identifier, spec.platform)
    raise ValueError(f"未知数据源：{spec.source}")


def format_price(value: float | None) -> str:
    if value is None:
        return "--"
    if value >= 1000:
        return f"${value:,.2f}"
    if value >= 1:
        text = f"${value:,.4f}"
    elif value >= 0.01:
        text = f"${value:,.6f}"
    else:
        text = f"${value:.10g}"
    return text if "e" in text else text.rstrip("0").rstrip(".")


def format_axis_price(value: float) -> str:
    if value >= 1:
        return f"${value:.2f}"
    if value >= 0.01:
        return f"${value:.4f}".rstrip("0").rstrip(".")
    if value >= 0.0001:
        return f"${value:.6f}".rstrip("0").rstrip(".")
    return f"${value:.2e}"


def compact_text(text: str, limit: int = 10) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    return f"{text[:limit]}..."


def compact_middle(text: str, limit: int = 72) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    head = max(12, limit // 2 - 2)
    tail = max(12, limit - head - 3)
    return f"{text[:head]}...{text[-tail:]}"


def anchored_compact_position(
    old_x: int,
    old_y: int,
    old_width: int,
    old_height: int,
    new_width: int,
    new_height: int,
    screen_width: int,
    screen_height: int,
) -> tuple[int, int]:
    right_margin = screen_width - (old_x + old_width)
    bottom_margin = screen_height - (old_y + old_height)
    new_x = old_x + old_width - new_width if right_margin <= old_x else old_x
    new_y = old_y + old_height - new_height if bottom_margin <= old_y else old_y
    return new_x, new_y


def normalize_theme(value: str) -> str:
    return THEME_NAMES.get(str(value).strip(), "dark")


def format_pct(value: float | None) -> str:
    if value is None or math.isnan(value):
        return "--"
    sign = "+" if value > 0 else ""
    return f"{sign}{value:.2f}%"


class CryptoMonitorApp:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title(APP_NAME)
        self.root.configure(bg=BG)
        self.root.geometry("620x540+160+120")
        self.root.minsize(520, 260)
        self.root.overrideredirect(True)

        self.tokens: list[TokenSpec] = []
        self.rows: dict[str, dict[str, tk.Widget]] = {}
        self.result_queue: queue.Queue[tuple[str, TokenSpec | None, object]] = queue.Queue()
        self.stop_event = threading.Event()
        self.poll_interval = 15
        self.last_age_check = 0.0
        self.worker: threading.Thread | None = None
        self.coingecko_retry_after_id: str | None = None
        self.last_coingecko_refresh = 0.0
        self.coingecko_backoff_until = 0.0
        self.unlocked_geometry: str | None = None
        self.tray_icon: pystray.Icon | None = None
        self.tray_thread: threading.Thread | None = None
        self.force_exit = False
        self.locked = False
        self.drag_anchor: tuple[int, int] | None = None

        self.source_var = tk.StringVar(value="Auto")
        self.identifier_var = tk.StringVar()
        self.platform_var = tk.StringVar(value="auto")
        self.interval_var = tk.IntVar(value=15)
        self.opacity_var = tk.IntVar(value=84)
        self.theme_var = tk.StringVar(value="黑色")
        self.status_var = tk.StringVar(value="添加后会立即试取价格；点击启动后持续监控。")

        self.setup_style()
        self.build_ui()
        self.load_config()
        self.render_tokens()
        self.preview_token_prices()
        self.root.after(250, self.process_queue)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    def setup_style(self) -> None:
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(
            "Dark.TCombobox",
            fieldbackground=TEXT if normalize_theme(self.theme_var.get()) == "dark" else PANEL,
            background=TEXT if normalize_theme(self.theme_var.get()) == "dark" else PANEL,
            selectbackground=TEXT if normalize_theme(self.theme_var.get()) == "dark" else PANEL,
            selectforeground=BG if normalize_theme(self.theme_var.get()) == "dark" else TEXT,
            foreground=TEXT,
            arrowcolor=BG if normalize_theme(self.theme_var.get()) == "dark" else TEXT,
            bordercolor=ACCENT,
            lightcolor=LINE,
            darkcolor=LINE,
        )
        style.map(
            "Dark.TCombobox",
            fieldbackground=[("readonly", TEXT if normalize_theme(self.theme_var.get()) == "dark" else PANEL)],
            foreground=[("readonly", BG if normalize_theme(self.theme_var.get()) == "dark" else TEXT)],
            selectbackground=[("readonly", TEXT if normalize_theme(self.theme_var.get()) == "dark" else PANEL)],
            selectforeground=[("readonly", BG if normalize_theme(self.theme_var.get()) == "dark" else TEXT)],
        )
        style.configure(
            "Dark.Horizontal.TScale",
            background=BG,
            troughcolor=PANEL_2,
            bordercolor=LINE,
            lightcolor=LINE,
            darkcolor=LINE,
        )
        style.configure(
            "Dark.TSpinbox",
            fieldbackground=PANEL_2,
            background=PANEL_2,
            foreground=TEXT,
            arrowcolor=TEXT,
            bordercolor=LINE,
            lightcolor=LINE,
            darkcolor=LINE,
        )

    def build_ui(self) -> None:
        self.header = tk.Frame(self.root, bg=PANEL, height=38)
        self.header.pack(fill="x")
        self.header.pack_propagate(False)
        self.header.bind("<ButtonPress-1>", self.start_drag)
        self.header.bind("<B1-Motion>", self.drag_window)

        title = tk.Label(
            self.header,
            text="Crypto Mini Monitor",
            bg=PANEL,
            fg=TEXT,
            font=("Microsoft YaHei UI", 10, "bold"),
        )
        title.pack(side="left", padx=(14, 8))
        title.bind("<ButtonPress-1>", self.start_drag)
        title.bind("<B1-Motion>", self.drag_window)

        self.lock_badge = tk.Label(
            self.header,
            text="未锁定",
            bg=PANEL_2,
            fg=MUTED,
            padx=8,
            pady=2,
            font=("Microsoft YaHei UI", 8),
        )
        self.lock_badge.pack(side="left")

        self.unlock_button = tk.Button(
            self.header,
            text="解锁",
            command=self.unlock,
            bg=YELLOW,
            fg="#141414",
            activebackground="#ffd666",
            relief="flat",
            padx=10,
            pady=3,
            font=("Microsoft YaHei UI", 9, "bold"),
        )

        self.close_button = tk.Button(
            self.header,
            text="×",
            command=self.on_close,
            bg=PANEL,
            fg=MUTED,
            activebackground=RED,
            activeforeground="#ffffff",
            relief="flat",
            width=4,
            font=("Segoe UI", 13),
        )
        self.close_button.pack(side="right", fill="y")
        self.file_buttons = tk.Frame(self.header, bg=PANEL)
        self.file_buttons.pack(side="right", padx=6)
        for title_text, callback in [("导入", self.import_settings), ("导出", self.export_settings)]:
            ttk.Button(self.file_buttons, text=title_text, width=5, command=callback).pack(side="left", padx=2)

        self.body = tk.Frame(self.root, bg=BG)
        self.body.pack(fill="both", expand=True, padx=12, pady=10)

        self.control_frame = tk.Frame(self.body, bg=BG)
        self.control_frame.pack(fill="x", pady=(0, 10))

        row1 = tk.Frame(self.control_frame, bg=BG)
        row1.pack(fill="x")

        self.source_box = ttk.Combobox(
            row1,
            textvariable=self.source_var,
            values=SOURCES,
            width=12,
            state="readonly",
            style="Dark.TCombobox",
        )
        self.source_box.pack(side="left", padx=(0, 8), ipady=3)

        self.identifier_entry = tk.Entry(
            row1,
            textvariable=self.identifier_var,
            bg=PANEL_2,
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            font=("Consolas", 10),
        )
        self.identifier_entry.pack(side="left", fill="x", expand=True, ipady=6, padx=(0, 8))
        self.identifier_entry.bind("<Return>", lambda _event: self.add_token())

        self.platform_box = ttk.Combobox(
            row1,
            textvariable=self.platform_var,
            values=CHAIN_OPTIONS,
            width=19,
            style="Dark.TCombobox",
        )
        self.platform_box.pack(side="left", padx=(0, 8), ipady=3)

        self.add_button = tk.Button(
            row1,
            text="添加",
            command=self.add_token,
            bg=ACCENT,
            fg="#ffffff",
            activebackground="#2f8fee",
            relief="flat",
            padx=14,
            pady=5,
            font=("Microsoft YaHei UI", 9, "bold"),
        )
        self.add_button.pack(side="left")

        row2 = tk.Frame(self.control_frame, bg=BG)
        row2.pack(fill="x", pady=(8, 0))

        hint = tk.Label(row2, text="Auto 自动选择数据源", bg=BG, fg=MUTED, font=("Microsoft YaHei UI", 8))
        hint.pack(side="left")

        settings = tk.Frame(row2, bg=BG)
        settings.pack(side="right")

        tk.Label(
            settings,
            text="刷新",
            bg=BG,
            fg=MUTED,
            font=("Microsoft YaHei UI", 8),
        ).pack(side="left", padx=(0, 4))

        self.interval_spin = ttk.Spinbox(
            settings,
            from_=1,
            to=120,
            increment=1,
            textvariable=self.interval_var,
            width=3,
            style="Dark.TSpinbox",
        )
        self.interval_spin.pack(side="left", padx=(0, 6), ipady=2)

        tk.Label(
            settings,
            text="透明",
            bg=BG,
            fg=MUTED,
            font=("Microsoft YaHei UI", 8),
        ).pack(side="left", padx=(0, 4))

        self.opacity_scale = ttk.Scale(
            settings,
            from_=35,
            to=100,
            orient="horizontal",
            variable=self.opacity_var,
            command=lambda _value: self.on_setting_changed(),
            length=54,
            style="Dark.Horizontal.TScale",
        )
        self.opacity_scale.pack(side="left", padx=(0, 4))

        self.opacity_label = tk.Label(
            settings,
            text="84%",
            bg=BG,
            fg=MUTED,
            width=4,
            anchor="e",
            font=("Consolas", 8),
        )
        self.opacity_label.pack(side="left", padx=(0, 6))

        self.theme_button = tk.Button(
            settings,
            text="黑",
            command=self.toggle_theme,
            bg=PANEL_2,
            fg=TEXT,
            activebackground=PANEL_2,
            activeforeground=TEXT,
            relief="flat",
            width=3,
            padx=4,
            pady=4,
            font=("Microsoft YaHei UI", 9, "bold"),
        )
        self.theme_button.pack(side="left", padx=(0, 6))

        self.start_button = tk.Button(
            settings,
            text="启动",
            command=self.start_monitoring,
            bg=GREEN,
            fg="#101317",
            activebackground="#62e3a3",
            relief="flat",
            padx=10,
            pady=4,
            font=("Microsoft YaHei UI", 9, "bold"),
        )
        self.start_button.pack(side="left")

        self.list_container = tk.Frame(self.body, bg=BG)
        self.list_container.pack(fill="both", expand=True)

        self.list_canvas = tk.Canvas(self.list_container, bg=BG, highlightthickness=0)
        self.list_scrollbar = tk.Scrollbar(
            self.list_container,
            orient="vertical",
            command=self.list_canvas.yview,
            bg=PANEL,
            troughcolor=BG,
            activebackground=PANEL_2,
            relief="flat",
        )
        self.list_canvas.configure(yscrollcommand=self.list_scrollbar.set)
        self.list_canvas.pack(side="left", fill="both", expand=True)
        self.list_scrollbar.pack(side="right", fill="y")

        self.list_frame = tk.Frame(self.list_canvas, bg=BG)
        self.list_window = self.list_canvas.create_window((0, 0), window=self.list_frame, anchor="nw")
        self.list_frame.bind("<Configure>", self.update_scroll_region)
        self.list_canvas.bind("<Configure>", self.resize_list_window)
        self.list_canvas.bind("<MouseWheel>", self.on_mousewheel)
        self.list_frame.bind("<MouseWheel>", self.on_mousewheel)
        self.root.bind_all("<MouseWheel>", self.on_mousewheel)

        self.footer = tk.Frame(self.root, bg=PANEL, height=30)
        self.footer.pack(fill="x")
        self.footer.pack_propagate(False)
        tk.Label(
            self.footer,
            textvariable=self.status_var,
            bg=PANEL,
            fg=MUTED,
            anchor="w",
            font=("Microsoft YaHei UI", 8),
        ).pack(fill="both", expand=True, padx=12)

    def apply_settings(self, settings) -> None:
        interval, opacity, theme, self.tokens = settings
        self.interval_var.set(interval)
        self.opacity_var.set(opacity)
        self.theme_var.set("白色" if theme == "light" else "黑色")
        self.apply_theme(theme, rerender=False)
        self.update_opacity_label()

    def load_config(self) -> None:
        if not CONFIG_PATH.exists():
            return
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            # Older versions allowed manually typed out-of-range intervals.
            if isinstance(data, dict):
                data["interval"] = max(1, min(120, int(data.get("interval", 15))))
            self.apply_settings(read_settings(data))
        except Exception as exc:
            self.status_var.set(f"配置读取失败：{exc}")
            self.config_unreadable = True

    def settings_data(self) -> dict:
        try:
            interval = max(1, min(120, int(self.interval_var.get())))
        except (ValueError, tk.TclError):
            interval = 15
        return {
            "interval": interval,
            "opacity": int(self.opacity_var.get() or 84),
            "theme": normalize_theme(self.theme_var.get()),
            "tokens": [token.to_config() for token in self.tokens],
        }

    def save_config(self) -> None:
        if getattr(self, "config_unreadable", False):
            if not messagebox.askyesno(APP_NAME, "原配置无法读取。是否用当前设置覆盖它？", parent=self.root):
                return
            self.config_unreadable = False
        APP_DIR.mkdir(parents=True, exist_ok=True)
        temp = CONFIG_PATH.with_suffix(".tmp")
        temp.write_text(json.dumps(self.settings_data(), indent=2, ensure_ascii=False), encoding="utf-8")
        temp.replace(CONFIG_PATH)

    def export_settings(self) -> None:
        path = filedialog.asksaveasfilename(parent=self.root, defaultextension=".json",
                                           initialfile="watchlist.json", filetypes=[("JSON", "*.json")])
        if path:
            try:
                Path(path).write_text(json.dumps(self.settings_data(), indent=2, ensure_ascii=False), encoding="utf-8")
                self.status_var.set("配置已导出。")
            except OSError as exc:
                messagebox.showerror(APP_NAME, str(exc), parent=self.root)

    def import_settings(self) -> None:
        path = filedialog.askopenfilename(parent=self.root, filetypes=[("JSON", "*.json")])
        if not path:
            return
        try:
            with open(path, "rb") as stream:
                raw = stream.read(131073)
            if len(raw) > 131072:
                raise ValueError("配置文件超过 128 KB")
            settings = read_settings(json.loads(raw.decode("utf-8-sig")))
        except (ValueError, OSError, OverflowError, RecursionError) as exc:
            messagebox.showerror(APP_NAME, f"无法导入：{exc}", parent=self.root)
            return
        if not messagebox.askyesno(APP_NAME, f"用文件中的 {len(settings[3])} 个监控项和设置替换当前配置？",
                                  parent=self.root):
            return
        self.apply_settings(settings)
        self.save_config()
        self.render_tokens()
        self.status_var.set("配置已导入。")
        self.preview_token_prices()

    def edit_limits(self, spec: TokenSpec) -> None:
        result = LimitDialog(self.root, spec).result
        if result is not None:
            spec.low, spec.high = result
            spec.zone = ""
            self.save_config()
            self.render_tokens()
            self.status_var.set("预警已保存，启动监控后生效。")

    def update_opacity_label(self) -> None:
        if hasattr(self, "opacity_label"):
            self.opacity_label.configure(text=f"{int(float(self.opacity_var.get()))}%")

    def on_setting_changed(self) -> None:
        self.update_opacity_label()
        if self.locked:
            self.root.attributes("-alpha", self.lock_opacity())
        self.save_config()

    def on_theme_changed(self) -> None:
        self.apply_theme(normalize_theme(self.theme_var.get()), rerender=True)
        self.save_config()

    def toggle_theme(self) -> None:
        current = normalize_theme(self.theme_var.get())
        self.theme_var.set("白色" if current == "dark" else "黑色")
        self.on_theme_changed()

    def lock_opacity(self) -> float:
        return max(35, min(100, int(float(self.opacity_var.get())))) / 100

    def apply_theme(self, theme: str, rerender: bool = True) -> None:
        global BG, PANEL, PANEL_2, TEXT, MUTED, LINE, ACCENT, GREEN, RED, YELLOW
        global LOCK_BG, DELETE_BG, GREEN_FILL, RED_FILL, GREEN_DOT, RED_DOT

        palette = THEMES[normalize_theme(theme)]
        BG = palette["BG"]
        PANEL = palette["PANEL"]
        PANEL_2 = palette["PANEL_2"]
        TEXT = palette["TEXT"]
        MUTED = palette["MUTED"]
        LINE = palette["LINE"]
        ACCENT = palette["ACCENT"]
        GREEN = palette["GREEN"]
        RED = palette["RED"]
        YELLOW = palette["YELLOW"]
        LOCK_BG = palette["LOCK_BG"]
        DELETE_BG = palette["DELETE_BG"]
        GREEN_FILL = palette["GREEN_FILL"]
        RED_FILL = palette["RED_FILL"]
        GREEN_DOT = palette["GREEN_DOT"]
        RED_DOT = palette["RED_DOT"]

        self.setup_style()
        if hasattr(self, "root"):
            self.root.configure(bg=BG)
        if hasattr(self, "header"):
            self.header.configure(bg=PANEL)
            self.body.configure(bg=BG)
            self.control_frame.configure(bg=BG)
            self.list_container.configure(bg=BG)
            self.list_canvas.configure(bg=BG)
            self.list_frame.configure(bg=BG)
            self.footer.configure(bg=PANEL)
            for widget in self.root.winfo_children():
                self.apply_theme_to_children(widget)
            self.lock_badge.configure(bg=LOCK_BG if self.locked else PANEL_2, fg=GREEN if self.locked else MUTED)
            self.close_button.configure(bg=PANEL, fg=MUTED, activebackground=RED)
            self.unlock_button.configure(bg=YELLOW, fg="#141414")
            self.add_button.configure(bg=ACCENT, fg="#ffffff")
            self.start_button.configure(bg=GREEN, fg="#101317")
            if hasattr(self, "theme_button"):
                label = "白" if normalize_theme(self.theme_var.get()) == "light" else "黑"
                self.theme_button.configure(text=label, bg=PANEL_2, fg=TEXT, activebackground=PANEL_2, activeforeground=TEXT)
            self.update_opacity_label()
        if rerender and hasattr(self, "list_frame"):
            self.render_tokens()

    def apply_theme_to_children(self, widget: tk.Widget) -> None:
        for child in widget.winfo_children():
            klass = child.winfo_class()
            try:
                if klass in {"Frame", "Canvas"}:
                    child.configure(bg=BG)
                elif klass in {"Label"}:
                    current_bg = child.cget("bg")
                    panel_values = {palette["PANEL"] for palette in THEMES.values()}
                    muted_values = {palette["MUTED"] for palette in THEMES.values()}
                    green_values = {palette["GREEN"] for palette in THEMES.values()}
                    red_values = {palette["RED"] for palette in THEMES.values()}
                    fg = child.cget("fg")
                    child.configure(bg=PANEL if current_bg in panel_values else BG)
                    if fg in muted_values:
                        child.configure(fg=MUTED)
                    elif fg in green_values:
                        child.configure(fg=GREEN)
                    elif fg in red_values:
                        child.configure(fg=RED)
                    else:
                        child.configure(fg=TEXT)
                elif klass in {"Button"}:
                    pass
                elif klass in {"Entry"}:
                    child.configure(bg=PANEL_2, fg=TEXT, insertbackground=TEXT)
            except tk.TclError:
                pass
            self.apply_theme_to_children(child)

    def create_tray_image(self) -> Image.Image:
        size = 64
        image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((6, 6, 58, 58), radius=14, fill=PANEL)
        draw.ellipse((18, 18, 46, 46), fill=ACCENT)
        draw.ellipse((26, 26, 38, 38), fill=YELLOW)
        return image

    def ensure_tray_icon(self) -> None:
        if self.tray_icon is not None:
            self.tray_icon.icon = self.create_tray_image()
            return

        menu = pystray.Menu(
            pystray.MenuItem("显示", lambda _icon, _item: self.root.after(0, self.bring_window_to_front)),
            pystray.MenuItem("解锁", lambda _icon, _item: self.root.after(0, self.unlock_from_tray)),
            pystray.MenuItem("退出", lambda _icon, _item: self.root.after(0, self.exit_from_tray)),
        )
        self.tray_icon = pystray.Icon(APP_NAME, self.create_tray_image(), APP_NAME, menu)
        self.tray_icon.title = APP_NAME
        self.tray_thread = threading.Thread(target=self.tray_icon.run, daemon=True)
        self.tray_thread.start()

    def enter_locked_tray_mode(self) -> None:
        self.ensure_tray_icon()
        self.set_taskbar_visible(False)
        self.bring_window_to_front()

    def exit_locked_tray_mode(self) -> None:
        self.set_taskbar_visible(True)
        self.stop_tray_icon()
        self.bring_window_to_front()

    def set_taskbar_visible(self, visible: bool) -> None:
        try:
            self.root.withdraw()
            self.root.attributes("-toolwindow", not visible)
            self.root.deiconify()
        except tk.TclError:
            pass

    def bring_window_to_front(self) -> None:
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True if self.locked else False)

    def unlock_from_tray(self) -> None:
        self.bring_window_to_front()
        if self.locked:
            self.unlock()

    def exit_from_tray(self) -> None:
        self.force_exit = True
        self.stop_tray_icon()
        self.on_close()

    def stop_tray_icon(self) -> None:
        if self.tray_icon is not None:
            try:
                self.tray_icon.stop()
            except Exception:
                pass
            self.tray_icon = None
            self.tray_thread = None

    def update_scroll_region(self, _event: tk.Event | None = None) -> None:
        self.list_canvas.configure(scrollregion=self.list_canvas.bbox("all"))

    def resize_list_window(self, event: tk.Event) -> None:
        self.list_canvas.itemconfigure(self.list_window, width=event.width)

    def on_mousewheel(self, event: tk.Event) -> None:
        self.list_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def render_tokens(self) -> None:
        for child in self.list_frame.winfo_children():
            child.destroy()
        self.rows.clear()

        if not self.tokens:
            empty = tk.Label(
                self.list_frame,
                text="还没有监控项",
                bg=BG,
                fg=MUTED,
                font=("Microsoft YaHei UI", 11),
            )
            empty.pack(expand=True)
            return

        for spec in self.tokens:
            if self.locked:
                self.render_compact_token(spec)
                self.update_row(spec)
                continue

            card_bg = DELETE_BG if spec.pending_delete else PANEL
            border = RED if spec.pending_delete else LINE
            card = tk.Frame(self.list_frame, bg=card_bg, highlightthickness=1, highlightbackground=border)
            card.pack(fill="x", pady=(0, 8))

            top = tk.Frame(card, bg=card_bg)
            top.pack(fill="x", padx=10, pady=(8, 2))
            top.grid_columnconfigure(0, weight=1)

            left = tk.Frame(top, bg=card_bg)
            left.grid(row=0, column=0, sticky="ew", padx=(0, 8))

            alias_var = tk.StringVar(value=self.display_name(spec))
            name_label = tk.Entry(
                left,
                textvariable=alias_var,
                bg=card_bg,
                fg=TEXT,
                insertbackground=TEXT,
                relief="flat",
                font=("Microsoft YaHei UI", 10, "bold"),
            )
            name_label.pack(fill="x", ipady=1)
            name_label.bind("<Return>", lambda _event, uid=spec.uid, var=alias_var: self.update_alias(uid, var.get()))
            name_label.bind("<FocusOut>", lambda _event, uid=spec.uid, var=alias_var: self.update_alias(uid, var.get()))

            detail = tk.Label(
                left,
                text=self.detail_text(spec),
                bg=card_bg,
                fg=MUTED,
                anchor="w",
                font=("Microsoft YaHei UI", 8),
            )
            detail.pack(fill="x")

            right = tk.Frame(top, bg=card_bg)
            right.grid(row=0, column=1, sticky="e")

            price_label = tk.Label(
                right,
                text=format_price(spec.price),
                bg=card_bg,
                fg=TEXT,
                anchor="e",
                width=14,
                font=("Consolas", 11, "bold"),
            )
            price_label.pack(side="left", padx=(0, 10))

            change_label = tk.Label(
                right,
                text=format_pct(spec.change_pct),
                bg=card_bg,
                fg=self.change_color(spec.change_pct),
                anchor="e",
                width=9,
                font=("Consolas", 10, "bold"),
            )
            change_label.pack(side="left", padx=(0, 8))

            enabled = spec.low is not None or spec.high is not None
            tk.Button(right, text="已设预警" if enabled else "预警",
                      command=lambda item=spec: self.edit_limits(item),
                      bg=PANEL_2, fg=ACCENT if enabled else TEXT, relief="flat",
                      font=("Microsoft YaHei UI", 9), padx=6, pady=2).pack(side="left", padx=(0, 6))

            remove_button = tk.Button(
                right,
                text="撤销" if spec.pending_delete else "×",
                command=lambda uid=spec.uid: self.mark_or_remove_token(uid),
                bg=RED if spec.pending_delete else PANEL_2,
                fg="#ffffff" if spec.pending_delete else MUTED,
                activebackground=RED,
                activeforeground="#ffffff",
                relief="flat",
                padx=9,
                pady=2,
                font=("Microsoft YaHei UI", 9, "bold"),
            )
            remove_button.pack(side="left")

            canvas = tk.Canvas(card, height=86, bg=card_bg, highlightthickness=0)
            canvas.pack(fill="x", padx=10, pady=(2, 8))
            canvas.bind("<Configure>", lambda _event, uid=spec.uid: self.draw_chart(uid))

            self.rows[spec.uid] = {
                "card": card,
                "name": name_label,
                "alias_var": alias_var,
                "detail": detail,
                "price": price_label,
                "change": change_label,
                "canvas": canvas,
            }
            self.update_row(spec)

        self.update_scroll_region()

    def render_compact_token(self, spec: TokenSpec) -> None:
        card_bg = DELETE_BG if spec.pending_delete else PANEL
        border = RED if spec.pending_delete else LINE
        row = tk.Frame(self.list_frame, bg=card_bg, highlightthickness=1, highlightbackground=border)
        row.pack(fill="x", pady=(0, 6))

        name_label = tk.Label(
            row,
            text=compact_text(self.display_name(spec)),
            bg=card_bg,
            fg=TEXT,
            anchor="w",
            width=13,
            font=("Microsoft YaHei UI", 10, "bold"),
        )
        name_label.pack(side="left", padx=(8, 4), pady=9)

        price_label = tk.Label(
            row,
            text=format_price(spec.price),
            bg=card_bg,
            fg=TEXT,
            anchor="e",
            width=10,
            font=("Consolas", 11, "bold"),
        )
        price_label.pack(side="left", padx=(0, 4))

        change_label = tk.Label(
            row,
            text=format_pct(spec.change_pct),
            bg=card_bg,
            fg=self.change_color(spec.change_pct),
            anchor="e",
            width=8,
            font=("Consolas", 10, "bold"),
        )
        change_label.pack(side="left", padx=(0, 8))

        self.rows[spec.uid] = {
            "card": row,
            "name": name_label,
            "price": price_label,
            "change": change_label,
        }

    def display_name(self, spec: TokenSpec) -> str:
        alias = spec.alias.strip()
        if alias:
            return alias
        return self.default_display_name(spec)

    def default_display_name(self, spec: TokenSpec) -> str:
        resolved_source = spec.resolved_source or resolve_source(spec.source, spec.identifier)
        if resolved_source == "CoinGecko":
            platform, contract = split_coingecko_identifier(spec.identifier, spec.platform)
            platform = spec.resolved_platform or ("" if platform == "auto" else platform) or "auto"
            return shorten_contract(platform, contract)
        if resolved_source == "DEX":
            symbol = spec.resolved_symbol or extract_symbol_hint(spec.identifier)
            if spec.resolved_platform and symbol:
                return f"{spec.resolved_platform}:{symbol}"
            platform, contract = split_coingecko_identifier(spec.identifier, spec.platform)
            platform = spec.resolved_platform or ("" if platform == "auto" else platform) or "DEX"
            return shorten_contract(platform, contract)
        if spec.resolved_source:
            if spec.resolved_symbol:
                return spec.resolved_symbol
            return spec.identifier.strip().upper()
        return spec.identifier.strip().upper()

    def detail_text(self, spec: TokenSpec) -> str:
        source = spec.resolved_source or resolve_source(spec.source, spec.identifier)
        if source == "CoinGecko":
            platform, _contract = split_coingecko_identifier(spec.identifier, spec.platform)
            chain = spec.resolved_platform or ("" if platform == "auto" else platform)
            if chain:
                source = f"{source}/{chain}"
        elif source == "DEX":
            platform, _contract = split_coingecko_identifier(spec.identifier, spec.platform)
            chain = spec.resolved_platform or ("" if platform == "auto" else platform)
            if chain:
                source = f"DEX/{chain}"
        if spec.pending_delete:
            return f"{source} · 待删除，解锁后移除"
        updated = ""
        if spec.updated_at:
            updated = " · " + time.strftime("%H:%M:%S", time.localtime(spec.updated_at))
        return compact_middle(f"{source} · {spec.status}{updated}", 86)

    def add_token(self) -> None:
        if self.locked:
            return
        if len(self.tokens) >= 10:
            messagebox.showwarning(APP_NAME, "最多只能同时监控 10 种代币。")
            return

        source = self.source_var.get().strip() or "Auto"
        identifier = self.identifier_var.get().strip()
        platform = normalize_platform(self.platform_var.get())
        if not identifier or not identifier.isprintable() or len(identifier) > 512:
            messagebox.showwarning(APP_NAME, "请输入有效的合约地址或交易对。")
            return

        uid = make_uid(source, identifier, platform)
        if any(token.uid == uid for token in self.tokens):
            messagebox.showinfo(APP_NAME, "这个监控项已经存在。")
            return

        spec = TokenSpec(uid=uid, source=source, identifier=identifier, platform=platform, status="获取中")
        self.tokens.append(spec)
        self.identifier_var.set("")
        self.save_config()
        self.render_tokens()
        self.status_var.set(f"已添加 {len(self.tokens)}/10 个监控项，正在试取价格。")
        threading.Thread(target=self.refresh_specs, args=([spec], True), daemon=True).start()

    def update_alias(self, uid: str, value: str) -> None:
        spec = self.find_token(uid)
        if spec is None:
            return
        alias = value.strip()
        if alias == self.default_display_name(spec):
            alias = ""
        if spec.alias == alias:
            return
        spec.alias = alias[:512]
        self.save_config()
        self.update_row(spec)
        self.status_var.set("名称已更新。")

    def mark_or_remove_token(self, uid: str) -> None:
        spec = self.find_token(uid)
        if spec is None:
            return
        if self.locked:
            spec.pending_delete = not spec.pending_delete
            action = "已标记删除，解锁后会移除。" if spec.pending_delete else "已取消删除标记。"
            self.render_tokens()
            self.status_var.set(action)
            return
        self.tokens = [token for token in self.tokens if token.uid != uid]
        self.save_config()
        self.render_tokens()
        self.status_var.set(f"已删除，当前 {len(self.tokens)}/10 个监控项。")

    def remove_token(self, uid: str) -> None:
        self.mark_or_remove_token(uid)

    def preview_token_prices(self) -> None:
        if not self.tokens:
            return
        for spec in self.tokens:
            if spec.pending_delete:
                continue
            spec.status = "获取中"
        threading.Thread(target=self.refresh_specs, args=(list(self.tokens), True), daemon=True).start()
        self.render_tokens()
        self.status_var.set("正在试取已有监控项价格。")

    def start_monitoring(self) -> None:
        if not self.tokens:
            messagebox.showwarning(APP_NAME, "请先添加至少一个监控项。")
            return

        try:
            interval = int(self.interval_var.get())
        except (TypeError, ValueError, tk.TclError):
            interval = 15
        interval = max(1, min(120, interval))
        self.interval_var.set(interval)
        self.poll_interval = interval
        for spec in self.tokens:
            spec.zone = ""
            spec.retry_at = 0
            spec.failures = 0
        self.save_config()

        if self.coingecko_retry_after_id is not None:
            self.root.after_cancel(self.coingecko_retry_after_id)
            self.coingecko_retry_after_id = None
        self.locked = True
        self.unlocked_geometry = self.root.geometry()
        self.stop_event = threading.Event()
        self.root.attributes("-alpha", self.lock_opacity())
        self.root.attributes("-topmost", True)
        self.lock_badge.configure(text="已锁定", bg=LOCK_BG, fg=GREEN)
        self.file_buttons.pack_forget()
        self.close_button.pack_forget()
        self.unlock_button.pack(side="right", padx=(0, 8), pady=5)
        self.control_frame.pack_forget()
        self.compact_locked_window()
        self.render_tokens()
        self.status_var.set(f"监控中，每 {interval} 秒刷新。点击右上角“解锁”可移动或停止。")
        self.enter_locked_tray_mode()

        self.worker = threading.Thread(target=self.poll_loop, args=(self.stop_event,), daemon=True)
        self.worker.start()

    def unlock(self) -> None:
        removed_count = sum(1 for token in self.tokens if token.pending_delete)
        if removed_count:
            self.tokens = [token for token in self.tokens if not token.pending_delete]
            self.save_config()
        self.locked = False
        self.stop_event.set()
        self.root.attributes("-alpha", 1.0)
        self.root.attributes("-topmost", False)
        self.exit_locked_tray_mode()
        self.lock_badge.configure(text="未锁定", bg=PANEL_2, fg=MUTED)
        self.unlock_button.pack_forget()
        self.close_button.pack(side="right", fill="y")
        self.file_buttons.pack(side="right", padx=6)
        self.root.minsize(520, 260)
        if self.unlocked_geometry:
            self.root.geometry(self.unlocked_geometry)
            self.unlocked_geometry = None
        self.control_frame.pack(fill="x", pady=(0, 10), before=self.list_container)
        self.render_tokens()
        deleted = f"已移除 {removed_count} 个标记项。" if removed_count else ""
        self.status_var.set(f"已解锁，监控已暂停。{deleted}现在可以移动窗口或关闭软件。")

    def compact_locked_window(self) -> None:
        self.root.update_idletasks()
        old_x = self.root.winfo_x()
        old_y = self.root.winfo_y()
        old_width = max(1, self.root.winfo_width())
        old_height = max(1, self.root.winfo_height())
        width = 300
        height = min(620, max(150, 78 + len(self.tokens) * 44))
        x, y = anchored_compact_position(
            old_x,
            old_y,
            old_width,
            old_height,
            width,
            height,
            self.root.winfo_screenwidth(),
            self.root.winfo_screenheight(),
        )
        self.root.minsize(300, 140)
        self.root.geometry(f"{width}x{height}+{x}+{y}")

    def poll_loop(self, stop: threading.Event) -> None:
        while not stop.is_set():
            snapshot = list(self.tokens)
            self.refresh_specs(snapshot, False, stop)

            stop.wait(self.poll_interval)

    def coingecko_min_interval(self) -> int:
        return COINGECKO_PRO_MIN_SECONDS if os.getenv("COINGECKO_PRO_API_KEY") else COINGECKO_PUBLIC_MIN_SECONDS

    def schedule_coingecko_retry(self, delay_seconds: int) -> None:
        if self.locked or self.coingecko_retry_after_id is not None:
            return

        delay_ms = max(1, delay_seconds) * 1000

        def retry() -> None:
            self.coingecko_retry_after_id = None
            tokens = [token for token in self.tokens if not token.pending_delete]
            threading.Thread(target=self.refresh_specs, args=(tokens, True), daemon=True).start()

        self.coingecko_retry_after_id = self.root.after(delay_ms, retry)

    def refresh_specs(self, specs: list[TokenSpec], allow_defer: bool, stop: threading.Event | None = None) -> None:
        cex_specs: list[TokenSpec] = []
        coingecko_specs: list[TokenSpec] = []
        dex_specs: list[TokenSpec] = []
        for spec in specs:
            if spec.pending_delete or (not allow_defer and time.monotonic() < spec.retry_at):
                continue
            source = resolve_source(spec.source, spec.identifier)
            if source == "CoinGecko":
                coingecko_specs.append(spec)
            elif source == "DEX":
                dex_specs.append(spec)
            else:
                cex_specs.append(spec)

        for spec in cex_specs:
            if stop and stop.is_set():
                return
            self.fetch_once(spec)

        if coingecko_specs and not (stop and stop.is_set()):
            self.refresh_coingecko_specs(coingecko_specs, allow_defer)
        if dex_specs and not (stop and stop.is_set()):
            self.refresh_dex_specs(dex_specs)

    def refresh_dex_specs(self, specs: list[TokenSpec]) -> None:
        groups: dict[str, list[tuple[TokenSpec, str]]] = {}
        for spec in specs:
            platform, contract = split_coingecko_identifier(spec.identifier, spec.platform)
            contract = extract_contract(contract) or contract
            if not contract:
                self.result_queue.put(("error", spec, "DEX 需要合约地址，例如 0x..."))
                continue
            groups.setdefault(platform, []).append((spec, contract))

        for platform, items in groups.items():
            try:
                rows = query_dexscreener_pairs(platform, [contract for _spec, contract in items])
            except Exception as exc:
                for spec, _contract in items:
                    self.result_queue.put(("error", spec, str(exc)))
                continue
            for spec, contract in items:
                pair = rows.get(contract.lower())
                if not pair:
                    self.result_queue.put(("error", spec, "DEX 未找到该合约的交易池"))
                    continue
                try:
                    self.result_queue.put(("quote", spec, quote_from_dex_pair(contract, pair)))
                except Exception as exc:
                    self.result_queue.put(("error", spec, str(exc)))

    def queue_coingecko_wait(self, specs: list[TokenSpec], seconds: int, allow_defer: bool) -> None:
        seconds = max(1, int(seconds))
        for spec in specs:
            self.result_queue.put(("wait", spec, seconds))
        if allow_defer:
            self.result_queue.put(("defer", None, seconds))

    def refresh_coingecko_specs(self, specs: list[TokenSpec], allow_defer: bool) -> None:
        now = time.time()
        wait_for_backoff = self.coingecko_backoff_until - now
        if wait_for_backoff > 0:
            self.queue_coingecko_wait(specs, math.ceil(wait_for_backoff), allow_defer)
            return

        min_interval = self.coingecko_min_interval()
        wait_for_interval = self.last_coingecko_refresh + min_interval - now
        needs_first_price = any(spec.price is None for spec in specs)
        if self.last_coingecko_refresh and wait_for_interval > 0 and (not allow_defer or not needs_first_price):
            self.queue_coingecko_wait(specs, math.ceil(wait_for_interval), allow_defer)
            return

        self.last_coingecko_refresh = now
        try:
            self.fetch_coingecko_batch(specs)
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                self.coingecko_backoff_until = time.time() + max(min_interval, 60)
                self.queue_coingecko_wait(specs, math.ceil(self.coingecko_backoff_until - time.time()), allow_defer)
                return
            for spec in specs:
                self.result_queue.put(("error", spec, f"HTTP {exc.code}：{exc.reason}"))
        except Exception as exc:
            for spec in specs:
                self.result_queue.put(("error", spec, str(exc)))

    def fetch_coingecko_batch(self, specs: list[TokenSpec]) -> None:
        explicit: dict[str, list[tuple[TokenSpec, str]]] = {}
        auto_items: list[tuple[TokenSpec, str]] = []

        for spec in specs:
            platform, contract = split_coingecko_identifier(spec.identifier, spec.platform)
            if not contract:
                self.result_queue.put(("error", spec, "CoinGecko 需要合约地址，例如 ethereum:0x..."))
                continue
            cached_platform = CONTRACT_PLATFORM_CACHE.get(contract.lower())
            if platform == "auto" and not cached_platform:
                auto_items.append((spec, contract))
                continue
            explicit.setdefault(cached_platform or platform, []).append((spec, contract))

        for platform, items in explicit.items():
            rows = query_coingecko_contracts(platform, [contract for _spec, contract in items])
            for spec, contract in items:
                row = rows.get(contract.lower())
                if row:
                    self.queue_coingecko_quote(spec, platform, contract, row)
                else:
                    self.result_queue.put(("error", spec, f"CoinGecko 未在 {platform} 找到该合约"))

        unresolved = list(auto_items)
        for platform in COINGECKO_AUTO_PLATFORMS:
            if not unresolved:
                break
            rows = query_coingecko_contracts(platform, [contract for _spec, contract in unresolved])
            next_unresolved: list[tuple[TokenSpec, str]] = []
            for spec, contract in unresolved:
                row = rows.get(contract.lower())
                if row:
                    CONTRACT_PLATFORM_CACHE[contract.lower()] = platform
                    self.queue_coingecko_quote(spec, platform, contract, row)
                else:
                    next_unresolved.append((spec, contract))
            unresolved = next_unresolved

        for spec, _contract in unresolved:
            self.result_queue.put(("error", spec, "CoinGecko 未在自动探测链找到该合约"))

    def queue_coingecko_quote(self, spec: TokenSpec, platform: str, contract: str, row: dict) -> None:
        if "usd" not in row:
            self.result_queue.put(("error", spec, "CoinGecko 返回数据缺少 USD 价格"))
            return
        quote = Quote(
            source="CoinGecko",
            label=shorten_contract(platform, contract),
            price=float(row["usd"]),
            change_pct=float(row["usd_24h_change"]) if row.get("usd_24h_change") is not None else None,
            updated_at=float(row.get("last_updated_at") or time.time()),
            platform=platform,
        )
        self.result_queue.put(("quote", spec, quote))

    def fetch_once(self, spec: TokenSpec) -> None:
        try:
            quote = fetch_quote(spec)
            self.result_queue.put(("quote", spec, quote))
        except urllib.error.HTTPError as exc:
            self.result_queue.put(("error", spec, f"HTTP {exc.code}：{exc.reason}"))
        except Exception as exc:
            self.result_queue.put(("error", spec, str(exc)))

    def process_queue(self) -> None:
        changed = False
        while True:
            try:
                kind, spec, payload = self.result_queue.get_nowait()
            except queue.Empty:
                break

            if kind == "defer":
                self.schedule_coingecko_retry(int(payload))
                continue
            # Reject in-flight results for deleted or replaced watchlists.
            if spec is None or self.find_token(spec.uid) is not spec or spec.pending_delete:
                continue

            if kind == "quote" and isinstance(payload, Quote):
                if (not math.isfinite(payload.price) or payload.price <= 0
                        or not math.isfinite(payload.updated_at) or payload.updated_at > time.time() + 60):
                    kind, payload = "error", "行情数据无效"
                elif spec.updated_at is not None and payload.updated_at < spec.updated_at:
                    continue

            if kind == "quote" and isinstance(payload, Quote):
                spec.failed = False
                spec.failures = 0
                spec.retry_at = 0
                spec.price = payload.price
                spec.change_pct = payload.change_pct
                spec.status = "正常"
                spec.resolved_source = payload.source
                spec.resolved_platform = payload.platform
                spec.resolved_symbol = payload.symbol
                spec.updated_at = payload.updated_at
                spec.stale = spec.is_stale(time.time(), self.poll_interval)
                if self.locked:
                    self.notify_limit(spec)
                spec.history.append(payload.price)
                spec.history = spec.history[-72:]
                self.update_row(spec)
                changed = True
            elif kind == "error":
                spec.status = str(payload)[:90]
                spec.failed = spec.stale = True
                spec.failures = min(6, spec.failures + 1)
                delay = min(60, 2 ** spec.failures)
                spec.retry_at = time.monotonic() + delay
                self.update_row(spec)
                changed = True
            elif kind == "wait":
                seconds = int(payload)
                if spec.failed:
                    continue
                if spec.price is None:
                    spec.status = f"等待 CoinGecko 节流 {seconds}s"
                else:
                    spec.status = f"正常，CoinGecko {seconds}s 后刷新"
                self.update_row(spec)
                changed = True

        now = time.time()
        if now - self.last_age_check >= 1:
            self.last_age_check = now
            for spec in self.tokens:
                stale = spec.is_stale(now, self.poll_interval)
                if stale != spec.stale:
                    spec.stale = stale
                    self.update_row(spec)
                    changed = True

        if changed:
            active_tokens = [token for token in self.tokens if not token.pending_delete]
            ok_count = sum(1 for token in active_tokens if not token.stale and token.status.startswith("正常"))
            total = len(active_tokens)
            self.status_var.set(f"最近刷新：{time.strftime('%H:%M:%S')} · 正常 {ok_count}/{total}")
        self.root.after(250, self.process_queue)

    def notify_limit(self, spec: TokenSpec) -> None:
        zone = spec.check_alert()
        if not zone or self.tray_icon is None:
            return
        message = f"{self.display_name(spec)} 触及{zone} · {spec.price:.10g} ({spec.resolved_source})"
        try:
            self.tray_icon.notify(message[:200], "Crypto Mini Monitor · 价格预警")
        except Exception:
            # Notifications may be unsupported or disabled. Keep polling.
            self.root.bell()

    def find_token(self, uid: str) -> TokenSpec | None:
        for spec in self.tokens:
            if spec.uid == uid:
                return spec
        return None

    def update_row(self, spec: TokenSpec) -> None:
        widgets = self.rows.get(spec.uid)
        if not widgets:
            return
        if "alias_var" in widgets:
            current_focus = self.root.focus_get()
            if current_focus is not widgets["name"] and widgets["alias_var"].get() != self.display_name(spec):
                widgets["alias_var"].set(self.display_name(spec))
        else:
            widgets["name"].configure(text=compact_text(self.display_name(spec)))
        if "detail" in widgets:
            widgets["detail"].configure(text=self.detail_text(spec))
        widgets["price"].configure(text=format_price(spec.price), fg=MUTED if spec.stale else TEXT)
        widgets["change"].configure(
            text=("已过期" if spec.price is not None else "重试中") if spec.stale else format_pct(spec.change_pct),
            fg=RED if spec.stale else self.change_color(spec.change_pct),
            font=("Microsoft YaHei UI", 9, "bold") if spec.stale else ("Consolas", 10, "bold"),
        )
        if "canvas" in widgets:
            self.draw_chart(spec.uid)

    def draw_chart(self, uid: str) -> None:
        spec = self.find_token(uid)
        widgets = self.rows.get(uid)
        if spec is None or not widgets:
            return

        canvas = widgets["canvas"]
        canvas.delete("all")
        width = max(canvas.winfo_width(), 360)
        height = max(canvas.winfo_height(), 86)
        left_pad = 4
        top_pad = 8
        bottom_pad = 10
        axis_width = 70
        plot_right = width - axis_width
        plot_width = max(120, plot_right - left_pad)
        plot_height = height - top_pad - bottom_pad

        for index in range(4):
            y = top_pad + index * (plot_height / 3)
            canvas.create_line(left_pad, y, plot_right, y, fill=LINE, width=1)

        values = spec.history
        if len(values) < 2:
            canvas.create_text(
                left_pad,
                height // 2,
                text="等待价格数据",
                fill=MUTED,
                anchor="w",
                font=("Microsoft YaHei UI", 8),
            )
            return

        min_v = min(values)
        max_v = max(values)
        if math.isclose(min_v, max_v):
            y_values = [top_pad + plot_height / 2 for _ in values]
        else:
            y_values = [
                top_pad + plot_height - ((value - min_v) / (max_v - min_v)) * plot_height
                for value in values
            ]

        for index in range(4):
            ratio = 1 - index / 3
            value = min_v + (max_v - min_v) * ratio
            y = top_pad + index * (plot_height / 3)
            canvas.create_text(
                width - 6,
                y,
                text=format_axis_price(value),
                fill=MUTED,
                anchor="e",
                font=("Consolas", 8),
            )

        x_step = plot_width / max(len(values) - 1, 1)
        points: list[float] = []
        for index, y in enumerate(y_values):
            points.extend([left_pad + index * x_step, y])

        color = GREEN if values[-1] >= values[0] else RED
        fill = GREEN_FILL if color == GREEN else RED_FILL
        area_points = [left_pad, top_pad + plot_height] + points + [plot_right, top_pad + plot_height]
        canvas.create_polygon(*area_points, fill=fill, outline="")

        dot_color = GREEN_DOT if color == GREEN else RED_DOT
        for x in range(int(left_pad) + 6, int(plot_right), 10):
            for y in range(int(top_pad) + 6, int(top_pad + plot_height), 10):
                canvas.create_oval(x, y, x + 1, y + 1, fill=dot_color, outline="")

        canvas.create_line(*points, fill=color, width=2)

        last_x = left_pad + (len(values) - 1) * x_step
        last_y = y_values[-1]
        canvas.create_oval(last_x - 3, last_y - 3, last_x + 3, last_y + 3, fill=color, outline=color)

        tag_text = format_axis_price(values[-1])
        tag_width = min(64, max(42, 8 * len(tag_text)))
        tag_x1 = min(width - tag_width - 4, plot_right + 4)
        tag_y1 = max(4, min(height - 22, last_y - 10))
        canvas.create_rectangle(tag_x1, tag_y1, tag_x1 + tag_width, tag_y1 + 20, fill=color, outline=color)
        canvas.create_text(
            tag_x1 + tag_width / 2,
            tag_y1 + 10,
            text=tag_text,
            fill="#ffffff",
            anchor="center",
            font=("Consolas", 8, "bold"),
        )

        if values[0] > 0:
            local_pct = (values[-1] - values[0]) / values[0] * 100
            canvas.create_text(
                plot_right - 4,
                top_pad,
                text=f"{format_pct(local_pct)} 走势",
                fill=color,
                anchor="ne",
                font=("Consolas", 8),
            )

    @staticmethod
    def change_color(value: float | None) -> str:
        if value is None or math.isnan(value):
            return MUTED
        if value > 0:
            return GREEN
        if value < 0:
            return RED
        return MUTED

    def start_drag(self, event: tk.Event) -> None:
        if self.locked:
            return
        self.drag_anchor = (event.x_root - self.root.winfo_x(), event.y_root - self.root.winfo_y())

    def drag_window(self, event: tk.Event) -> None:
        if self.locked or self.drag_anchor is None:
            return
        x_offset, y_offset = self.drag_anchor
        self.root.geometry(f"+{event.x_root - x_offset}+{event.y_root - y_offset}")

    def on_close(self) -> None:
        if self.force_exit:
            self.stop_event.set()
            self.stop_tray_icon()
            self.save_config()
            self.root.destroy()
            return
        if self.locked:
            self.bring_window_to_front()
            return
        self.stop_event.set()
        self.stop_tray_icon()
        self.save_config()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


if __name__ == "__main__":
    CryptoMonitorApp().run()
