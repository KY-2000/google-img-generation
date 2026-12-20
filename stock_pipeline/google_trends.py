from __future__ import annotations

import hashlib
import importlib
import importlib.util
import json
import os
import random
import re
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Protocol
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .skill_rules import SKILL_TRENDS_PRESET_ID, load_skill_trends_keywords

DEFAULT_RSS_URL_TEMPLATE = "https://trends.google.com/trending/rss?geo={geo}"
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (compatible; google-img-generation-trends/1.0; +https://github.com/KY-2000/google-img-generation)"
)
DEFAULT_CACHE_DIR = Path("work_io/topic_finder/trends_cache")
MAX_BATCH_SIZE = 5
DEFAULT_DELAY_MIN = 3.0
DEFAULT_DELAY_MAX = 6.0
DEFAULT_RELATED_DELAY_MIN = 7.0
DEFAULT_RELATED_DELAY_MAX = 10.0
DEFAULT_CACHE_TTL_SECONDS = 604800.0  # 7 days (168h) for rolling commercial design trends
DEFAULT_RSS_TTL_SECONDS = 1800.0
DEFAULT_BACKOFF_BASE_SECONDS = 5.0
DEFAULT_MAX_RETRIES = 2
DEFAULT_MAX_RATE_LIMIT_ERRORS = 2
VALID_BACKENDS = ("auto", "trendspy", "trendspyg", "rss_only")

VALID_TRENDSPYG_ENGINES = ("http", "auto", "browser")

DEFAULT_RSS_GEOS: tuple[str, ...] = ("US", "GB", "DE", "FR", "NL", "MY")

GEO_PRESETS: dict[str, tuple[str, ...]] = {
    "global_stock": ("US", "GB", "DE", "FR", "NL", "MY"),
    "eu_core": ("GB", "DE", "FR", "NL"),
    "eu_full": ("GB", "DE", "FR", "NL", "IT", "ES", "SE"),
    "english_core": ("US", "GB", "CA", "AU", "MY"),
    "us_my": ("US", "MY"),
}

DEFAULT_DISCOVERY_CATEGORIES: dict[int, str] = {
    24: "Visual Art & Design",
    654: "Graphic Design",
    678: "Holidays & Seasonal Events",
    324: "Party & Holiday Supplies",
    71: "Food & Drink",
    293: "Weddings",
}

VIDEO_DISCOVERY_CATEGORIES: dict[int, str] = {
    1117: "Film & TV Production",
    211: "Online Video",
    497: "Multimedia Software",
    24: "Visual Art & Design",
    678: "Holidays & Seasonal Events",
}

KNOWN_CATEGORY_NAMES: dict[int, str] = {
    **DEFAULT_DISCOVERY_CATEGORIES,
    **VIDEO_DISCOVERY_CATEGORIES,
    25: "Advertising & Marketing",
    66: "Pets & Animals",
    70: "Gifts & Special Event Items",
    100: "Cards & Greetings",
    122: "Cooking & Recipes",
    137: "Homemaking & Interior Decor",
    145: "Spas & Beauty Services",
    234: "Make-Up & Cosmetics",
    269: "Gardening & Landscaping",
    284: "Crafts",
    290: "Packaging",
    316: "Comics & Animation",
    323: "Flowers",
    336: "Business Plans & Presentations",
    439: "Photographic & Digital Arts",
    574: "Stock Photography",
    578: "Skins Themes & Wallpapers",
    611: "Yoga & Pilates",
    700: "Teaching & Classroom Resources",
    907: "Baked Goods",
    916: "Coffee & Tea",
    956: "Event Planning",
    1116: "Film & TV Industry",
    1223: "Clip Art & Animated GIFs",
    1230: "Fiber & Textile Arts",
    1274: "Christian Holidays",
    1275: "Islamic Holidays",
    1299: "Machine Learning & Artificial Intelligence",
    1361: "Art & Craft Supplies",
    1375: "Business Cards & Stationary",
}

KEYWORD_PRESETS: dict[str, tuple[str, ...]] = {
    "stock_radar": (
        # Batch 1: Patterns & Backgrounds (comparable 2-word design terms)
        "floral pattern",
        "geometric pattern",
        "abstract background",
        "watercolor background",
        "botanical wallpaper",
        # Batch 2: Cards & Packaging (comparable scale; business card moved to cards_stationery)
        "greeting card",
        "gift wrap",
        "packaging design",
        "menu design",
        "invitation card",
        # Batch 3: Seasonal Q1 2027 Lead Window
        "christmas clipart",
        "new year card",
        "lunar new year",
        "ramadan",
        "valentine card",
    ),
    "patterns_textiles": (
        # Batch 1: Animal & Organic Surface Prints
        "cheetah print",
        "leopard print",
        "zebra print",
        "tortoiseshell pattern",
        "terrazzo pattern",
        # Batch 2: Heritage Craft & Fabric Repeats
        "paisley pattern",
        "damask pattern",
        "gingham pattern",
        "toile pattern",
        "block print",
        # Batch 3: Wallpapers & Tactile Surfaces
        "botanical wallpaper",
        "striped wallpaper",
        "linen texture",
        "marble texture",
        "plaster texture",
    ),
    "cards_stationery": (
        # Batch 1: Occasion & Personalized Cards
        "greeting card",
        "thank you card",
        "birthday card",
        "wedding invitation",
        "baby shower invitation",
        # Batch 2: Business & Editorial Stationery
        "business card",
        "letterhead design",
        "brand stationery",
        "book cover design",
        "certificate template",
        # Batch 3: Presentation & Digital Copy-Space
        "presentation background",
        "slide background",
        "minimalist background",
        "pastel background",
        "paper texture",
    ),
    "food_packaging": (
        # Batch 1: Everyday Food & Drink Illustrations
        "coffee illustration",
        "bakery illustration",
        "botanical illustration",
        "fruit illustration",
        "tea illustration",
        # Batch 2: Culinary Menus & Packaging
        "recipe card",
        "menu design",
        "cafe menu",
        "food packaging",
        "label design",
        # Batch 3: Gift & Confectionery Wrap
        "gift wrap",
        "wrapping paper",
        "gift bag",
        "chocolate packaging",
        "coffee packaging",
    ),
    "seasonal_2027": (
        # Batch 1: Jan-Feb 2027 Immediate Lead
        "lunar new year",
        "ramadan",
        "eid mubarak",
        "valentines day",
        "winter wallpaper",
        # Batch 2: Mar-May 2027 Early-Spring Lead
        "spring wallpaper",
        "easter clipart",
        "earth day",
        "mothers day card",
        "graduation card",
        # Batch 3: Jun-Oct 2027 Long Horizon
        "fathers day card",
        "summer pattern",
        "autumn wallpaper",
        "halloween clipart",
        "thanksgiving card",
    ),
    "discover_seeds": (
        # 10 broad stock-domain seeds (2 batches of 5) for fast trendspyg rising-query hunting
        "clipart",
        "wallpaper",
        "seamless pattern",
        "floral pattern",
        "greeting card",
        "gift wrap",
        "packaging design",
        "abstract background",
        "wedding invitation",
        "watercolor background",
    ),
    "discover_seeds_deep": (
        # 15 broad seeds (3 batches of 5) covering all 5 stock verticals for deep rising-query scans
        "clipart",
        "wallpaper",
        "seamless pattern",
        "floral pattern",
        "greeting card",
        "gift wrap",
        "packaging design",
        "abstract background",
        "wedding invitation",
        "watercolor background",
        "animal print",
        "paper texture",
        "recipe card",
        "business card",
        "botanical illustration",
    ),
    "evergreen": (
        "floral pattern",
        "abstract background",
        "watercolor background",
        "botanical wallpaper",
        "packaging design",
    ),
    SKILL_TRENDS_PRESET_ID: load_skill_trends_keywords(),
    "seasonal": (
        "christmas clipart",
        "new year card",
        "lunar new year",
        "ramadan",
        "valentine card",
    ),
    "video_radar": (
        # Batch 1: Motion Backgrounds & Loops (zero-face, high commercial reuse, ideal for seamless loops)
        "motion background",
        "loop background",
        "abstract video background",
        "gradient background video",
        "particle background",
        # Batch 2: Stock Footage & Ambient B-Roll
        "stock footage",
        "b roll footage",
        "aesthetic background video",
        "nature video background",
        "time lapse video",
        # Batch 3: Optical Overlays, Vertical 9:16 & Seasonal Video
        "light leak overlay",
        "bokeh background video",
        "vertical video background",
        "christmas video background",
        "new year video background",
    ),
    "video_motion_backgrounds": (
        # Batch 1: Fluid, Glass & Tactile 3D Loops
        "liquid background video",
        "fluid motion background",
        "glassmorphism background",
        "wavy background video",
        "minimalist video background",
        # Batch 2: Light Leaks, Film Grain & Optical Overlays
        "film grain overlay",
        "light leak overlay",
        "dust particles overlay",
        "sunlight shadow overlay",
        "bokeh light background",
        # Batch 3: Tech, Corporate & Stage LED Backdrops
        "tech background video",
        "corporate video background",
        "futuristic background video",
        "stage background video",
        "neon loop background",
    ),
    "video_broll_lifestyle": (
        # Batch 1: Food, Coffee & Culinary Slow-Motion
        "coffee pour slow motion",
        "matcha video",
        "cooking b roll",
        "bakery aesthetic video",
        "tea ceremony video",
        # Batch 2: Wellness, Cozy Ambience & Interiors
        "rain on window video",
        "candle flame video",
        "spa background video",
        "cozy fireplace video",
        "luxury interior video",
        # Batch 3: Nature, Weather & Aerial Scenery
        "ocean waves video",
        "forest aerial video",
        "sunset timelapse",
        "cherry blossom video",
        "snow falling background",
    ),
    "icon_sets_stylized": (
        # Batch 1: 2D Vector & Designer Icon Sets
        "flat vector icons",
        "duotone icon set",
        "monoline icons",
        "minimalist vector icons",
        "line art icon pack",
        # Batch 2: Stylized 2.5D & 3D Cartoon / Clay / Isometric Icons
        "3d clay icons",
        "isometric icon set",
        "cute 3d cartoon icons",
        "claymorphism illustration",
        "kawaii sticker icons",
        # Batch 3: 2D Commercial Illustrations & Surface Patterns
        "botanical watercolor clipart",
        "editorial gouache illustration",
        "seamless floral pattern",
        "risograph print illustration",
        "linocut botanical art",
    ),
    "stylized_discover_seeds": (
        # Batch 1: Stylized 2D/2.5D/3D Icons & Graphic Illustrations (balanced designer-search volume)
        "vector icons",
        "3d icons",
        "3d clay icons",
        "isometric illustration",
        "flat illustration",
        # Batch 2: Clipart, Stickers & Botanical Surface Art (balanced commercial-asset volume)
        "watercolor clipart",
        "cute stickers",
        "kawaii clipart",
        "botanical illustration",
        "seamless pattern",
    ),
    "video_discover_seeds": (
        # 10 broad stock-video seeds (2 batches of 5) for fast rising-query discovery on Web or YouTube
        "stock video",
        "stock footage",
        "motion background",
        "video background",
        "b roll",
        "video overlay",
        "animated background",
        "seamless loop",
        "aesthetic background video",
        "reels background",
    ),
}

_DATE_RANGE_PATTERN = re.compile(r"^(\d{4}-\d{2}-\d{2})\s+(\d{4}-\d{2}-\d{2})$")
_TRAFFIC_PATTERN = re.compile(r"^\s*([\d,.]+)\s*([KMBkmb])?\+?\s*$")

_RSS_SPORTS_OR_NEWS_RE = re.compile(
    r"\b("
    r"vs\.?|nfl|nba|mlb|nhl|ncaa|ufc|wwe|fifa|uefa|epl|f1|gp|grand prix|"
    r"premier league|champions league|europa league|la liga|serie a|bundesliga|ligue 1|eredivisie|"
    r"football|basketball|soccer|baseball|hockey|cricket|tennis|golf|boxing|"
    r"odds|playoffs|standings|score|scores|live score|matchday|highlights|week \d+|transfer|"
    r"tabla|jurulatih|hot fm|horoscope|lottery|toto|4d|magnum|weather|forecast|"
    r"box office|net worth|obituary|scandal|gossip|tariff|"
    r"espn|yahoo sports|cbs sports|fox sports|bein sports|bleacher report|"
    r"election|senate|congress|parliament|president|minister|immigration|council tax|steuerfahndung|"
    r"lawsuit|arrested|indicted|shooting|murder|earthquake|crash|flight status|pokemon|pokémon|"
    r"stock price|earnings|bitcoin price|crypto price|nikkei|euromillions|lotto|wetter|météo"
    r")\b",
    re.IGNORECASE,
)

_RSS_COMMERCIAL_CUE_RE = re.compile(
    r"\b("
    r"christmas|xmas|new year|lunar|chinese new year|valentine|easter|halloween|thanksgiving|"
    r"ramadan|eid|diwali|autumn|fall|winter|spring|summer|holiday|festival|seasonal|"
    r"floral|flower|rose|botanical|leaves|leaf|nature|garden|plant|"
    r"coffee|matcha|tea|bakery|pastry|cake|dessert|recipe|cooking|food|drink|cafe|"
    r"wedding|invitation|greeting|card|gift|packaging|wrapping|party|decor|interior|"
    r"wallpaper|background|pattern|texture|illustration|watercolor|gouache|linocut|risograph|"
    r"icon|icons|vector|clipart|sticker|stickers|cartoon|clay|claymation|claymorphism|"
    r"isometric|kawaii|chibi|doodle|origami|crochet|plush|pixel art|"
    r"aesthetic|design|craft|art|minimalist|vintage|retro|pastel|wellness|yoga|spa|travel|"
    r"footage|motion|timelapse|bokeh|cinematic|ambient|aurora|sunset|ocean|rain|snow|fireplace"
    r")\b",
    re.IGNORECASE,
)

# Movie/TV/entertainment IP, copyrighted characters, and consumer trademarks that pollute rising queries
_RISING_IP_OR_BRAND_NOISE_RE = re.compile(
    r"\b("
    r"movie|movies|film|films|tv show|television|series|episode|season \d+|trailer|soundtrack|cast|actor|actress|"
    r"netflix|disney|pixar|marvel|dc comics|dreamworks|aardman|laika|universal studios|warner bros|"
    r"nickelodeon|cartoon network|studio ghibli|ghibli|sanrio|anime|manga|"
    r"coraline|rudolph|chicken run|will vinton|california raisins|wallace and gromit|shaun the sheep|"
    r"gumby|nightmare before christmas|tim burton|grinch|mickey mouse|winnie the pooh|stitch|"
    r"hello kitty|kuromi|cinnamoroll|my melody|pompompurin|miffy|totoro|pikachu|pokemon|pokémon|"
    r"mario|zelda|minecraft|roblox|fortnite|barbie|lego|star wars|harry potter|spongebob|sponge bob|"
    r"peppa pig|bluey|snoopy|peanuts|simpsons|south park|garfield|naruto|one piece|genshin|"
    r"taylor swift|bts|blackpink|"
    r"hanz de fuko|nike|adidas|jordan|gucci|louis vuitton|chanel|prada|rolex|"
    r"iphone|ipad|macbook|imessage|samsung|tesla|porsche|ferrari|coca cola|pepsi|starbucks|mcdonald|"
    r"whatsapp|telegram|discord|instagram|tiktok|snapchat|facebook|youtube|spotify|pinterest|"
    r"amazon|walmart|target|temu|shein|etsy|canva|procreate|cricut|photoshop"
    r")\b",
    re.IGNORECASE,
)

# Informational/trivia/how-to queries that are not concrete visual stock subjects
_RISING_QUESTION_NOISE_RE = re.compile(
    r"^\s*(?:is|are|was|were|who|what|why|when|where|how\s+to|does|did|can\s+you|meaning\s+of|definition)\b",
    re.IGNORECASE,
)


def classify_rising_query(query: str) -> tuple[bool, str]:
    """Return (is_noise, reason) for a Google Trends rising/related query in stock ideation."""
    text = " ".join(str(query or "").split()).strip()
    if not text:
        return True, "empty"
    q_match = _RISING_QUESTION_NOISE_RE.search(text)
    if q_match:
        return True, f"question/trivia ({q_match.group(0).strip()})"
    ip_match = _RISING_IP_OR_BRAND_NOISE_RE.search(text)
    if ip_match:
        return True, f"movie/IP/brand ({ip_match.group(0).strip()})"
    news_match = _RSS_SPORTS_OR_NEWS_RE.search(text)
    if news_match:
        return True, f"sports/news ({news_match.group(0).strip()})"
    return False, ""


def is_rising_query_noise(query: str) -> bool:
    return classify_rising_query(query)[0]


def now_kl() -> datetime:
    try:
        zone = ZoneInfo("Asia/Kuala_Lumpur")
    except ZoneInfoNotFoundError:
        zone = timezone.utc
    return datetime.now(zone)


def now_kl_iso() -> str:
    return now_kl().isoformat(timespec="seconds")


def now_kl_stamp() -> str:
    return now_kl().strftime("%Y%m%d_r%H%M%S")


def write_json_atomic(payload: Any, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        prefix=f".{output_path.name}.",
        suffix=".tmp",
        dir=output_path.parent,
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        os.replace(temporary, output_path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def normalize_keywords(keywords: Iterable[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for raw in keywords:
        cleaned = " ".join(str(raw).strip().split())
        if not cleaned:
            continue
        key = cleaned.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(cleaned)
    return result


def batch_keywords(keywords: Iterable[str], batch_size: int = MAX_BATCH_SIZE) -> list[list[str]]:
    if not 1 <= batch_size <= MAX_BATCH_SIZE:
        raise ValueError(f"batch_size must be between 1 and {MAX_BATCH_SIZE}, got {batch_size}")
    cleaned = normalize_keywords(keywords)
    return [cleaned[i : i + batch_size] for i in range(0, len(cleaned), batch_size)]


def parse_approx_traffic(raw: str | None) -> int | None:
    if not raw:
        return None
    match = _TRAFFIC_PATTERN.match(raw)
    if not match:
        return None
    number_str, suffix = match.groups()
    try:
        value = float(number_str.replace(",", ""))
    except ValueError:
        return None
    multiplier = {"k": 1_000, "m": 1_000_000, "b": 1_000_000_000}.get((suffix or "").lower(), 1)
    return int(round(value * multiplier))


def is_closed_historical_timeframe(timeframe: str, *, today: date | None = None) -> bool:
    """Return True when timeframe is an explicit date window ending at least 2 days ago."""
    match = _DATE_RANGE_PATTERN.match(timeframe.strip())
    if not match:
        return False
    try:
        start_date = date.fromisoformat(match.group(1))
        end_date = date.fromisoformat(match.group(2))
    except ValueError:
        return False
    if end_date < start_date:
        return False
    ref_today = today or now_kl().date()
    return end_date <= (ref_today - timedelta(days=2))


def is_rate_limit_error(exc: BaseException) -> bool:
    name = type(exc).__name__.lower()
    if "quota" in name or "ratelimit" in name or "rate_limit" in name:
        return True
    code = getattr(exc, "code", None)
    if code == 429:
        return True
    response = getattr(exc, "response", None)
    if getattr(response, "status_code", None) == 429:
        return True
    message = str(exc).lower()
    return any(
        token in message
        for token in (
            "429",
            "too many requests",
            "rate limit",
            "quota exceeded",
            "quota",
        )
    )


def _local_tag(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def _child_text(element: ET.Element, local_name: str) -> str:
    for child in element:
        if _local_tag(child.tag) == local_name and child.text:
            return child.text.strip()
    return ""


def parse_trends_rss_xml(xml_text: str, *, geo: str) -> list[dict[str, Any]]:
    root = ET.fromstring(xml_text)
    channel = None
    for child in root:
        if _local_tag(child.tag) == "channel":
            channel = child
            break
    if channel is None:
        return []

    items: list[dict[str, Any]] = []
    for node in channel:
        if _local_tag(node.tag) != "item":
            continue
        title = _child_text(node, "title")
        if not title:
            continue
        approx_traffic = _child_text(node, "approx_traffic") or None
        news_items: list[dict[str, str]] = []
        for child in node:
            if _local_tag(child.tag) != "news_item":
                continue
            news_title = _child_text(child, "news_item_title")
            news_url = _child_text(child, "news_item_url")
            news_source = _child_text(child, "news_item_source")
            if news_title or news_url:
                news_items.append(
                    {
                        "title": news_title,
                        "source": news_source,
                        "url": news_url,
                    }
                )
        items.append(
            {
                "geo": geo.upper(),
                "title": title,
                "approx_traffic": approx_traffic,
                "approx_traffic_num": parse_approx_traffic(approx_traffic),
                "pub_date": _child_text(node, "pubDate") or None,
                "link": _child_text(node, "link") or None,
                "picture": _child_text(node, "picture") or None,
                "news_items": news_items,
            }
        )
    return annotate_rss_items(items)


def classify_rss_item(item: dict[str, Any]) -> dict[str, Any]:
    """Tag an RSS trend item as CANDIDATE, REVIEW, or NOISE for stock asset ideation."""
    title = str(item.get("title") or "")
    news_parts: list[str] = []
    for news in item.get("news_items") or []:
        if isinstance(news, dict):
            news_parts.append(str(news.get("title") or ""))
            news_parts.append(str(news.get("source") or ""))
    haystack = " ".join([title, *news_parts])

    noise_match = _RSS_SPORTS_OR_NEWS_RE.search(haystack)
    if noise_match:
        fit = "NOISE"
        reason = f"sports/news signal ({noise_match.group(0)})"
    else:
        cue_match = _RSS_COMMERCIAL_CUE_RE.search(haystack)
        if cue_match:
            fit = "CANDIDATE"
            reason = f"visual/seasonal cue ({cue_match.group(0)})"
        else:
            fit = "REVIEW"
            reason = "general trend (verify commercial/IP safety)"

    enriched = dict(item)
    enriched["commercial_fit"] = fit
    enriched["commercial_reason"] = reason
    return enriched


def annotate_rss_items(items: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return [classify_rss_item(item) for item in items]


def _numeric_rising_value(value: Any) -> int:
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value).strip().lower()
    if "breakout" in text:
        return 1_000_000
    digits = re.sub(r"[^\d]", "", text)
    return int(digits) if digits else 0


def build_discover_highlights(
    rss_sections: list[dict[str, Any]],
    category_trends: list[dict[str, Any]],
    iot_section: dict[str, Any],
    related_queries: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    fit_rank = {"CANDIDATE": 0, "REVIEW": 1, "NOISE": 2}
    rss_counts = {"CANDIDATE": 0, "REVIEW": 0, "NOISE": 0}
    rss_non_noise: list[dict[str, Any]] = []
    seen_rss: set[str] = set()

    for section in rss_sections:
        for raw_item in section.get("items") or []:
            item = raw_item if "commercial_fit" in raw_item else classify_rss_item(raw_item)
            fit = item.get("commercial_fit", "REVIEW")
            rss_counts[fit] = rss_counts.get(fit, 0) + 1
            if fit == "NOISE":
                continue
            dedupe_key = str(item.get("title", "")).casefold()
            if dedupe_key in seen_rss:
                continue
            seen_rss.add(dedupe_key)
            rss_non_noise.append(
                {
                    "geo": item.get("geo"),
                    "title": item.get("title"),
                    "approx_traffic": item.get("approx_traffic"),
                    "approx_traffic_num": item.get("approx_traffic_num") or 0,
                    "commercial_fit": fit,
                    "commercial_reason": item.get("commercial_reason"),
                }
            )

    rss_non_noise.sort(
        key=lambda x: (fit_rank.get(x["commercial_fit"], 9), -(x["approx_traffic_num"] or 0))
    )

    category_rising: list[dict[str, Any]] = []
    category_rising_filtered = 0
    seen_queries: set[str] = set()
    for entry in category_trends:
        if entry.get("status") != "ok":
            continue
        cat_id = entry.get("category_id")
        cat_name = entry.get("category_name")
        for row in entry.get("rising") or []:
            query = str(row.get("query") or "").strip()
            if not query:
                continue
            if is_rising_query_noise(query):
                category_rising_filtered += 1
                continue
            q_key = query.casefold()
            if q_key in seen_queries:
                continue
            seen_queries.add(q_key)
            category_rising.append(
                {
                    "category_id": cat_id,
                    "category_name": cat_name,
                    "query": query,
                    "value": row.get("value"),
                    "formatted_value": row.get("formatted_value"),
                }
            )
    category_rising.sort(key=lambda x: -_numeric_rising_value(x.get("value")))

    related_rising: list[dict[str, Any]] = []
    related_rising_filtered = 0
    seen_related: set[str] = set()
    for seed_kw, entry in (related_queries or {}).items():
        if entry.get("status") != "ok":
            continue
        for row in entry.get("rising") or []:
            query = str(row.get("query") or "").strip()
            if not query:
                continue
            if is_rising_query_noise(query):
                related_rising_filtered += 1
                continue
            q_key = query.casefold()
            if q_key in seen_related:
                continue
            seen_related.add(q_key)
            related_rising.append(
                {
                    "seed_keyword": seed_kw,
                    "query": query,
                    "value": row.get("value"),
                    "formatted_value": row.get("formatted_value"),
                }
            )
    related_rising.sort(key=lambda x: -_numeric_rising_value(x.get("value")))

    radar_ranked: list[dict[str, Any]] = []
    for kw, entry in (iot_section.get("keywords") or {}).items():
        summary = entry.get("summary") or {}
        radar_ranked.append(
            {
                "keyword": kw,
                "latest": summary.get("latest"),
                "mean": summary.get("mean"),
                "max": summary.get("max"),
                "momentum_pct": summary.get("momentum_pct"),
                "from_cache": bool(entry.get("from_cache", False)),
            }
        )
    radar_ranked.sort(
        key=lambda x: (
            x["momentum_pct"] is None,
            -(x["momentum_pct"] if x["momentum_pct"] is not None else -1e9),
            -(x["latest"] if x["latest"] is not None else -1),
        )
    )

    return {
        "rss_counts": rss_counts,
        "rss_candidates": rss_non_noise,
        "category_rising": category_rising[:25],
        "related_rising": related_rising[:30],
        "filtered_counts": {
            "category_rising": category_rising_filtered,
            "related_rising": related_rising_filtered,
        },
        "radar_ranked": radar_ranked,
    }


def fetch_trends_rss_xml(
    geo: str = "US",
    *,
    timeout: float = 20.0,
    user_agent: str = DEFAULT_USER_AGENT,
) -> str:
    safe_geo = urllib.parse.quote(geo.strip().upper() or "US")
    url = DEFAULT_RSS_URL_TEMPLATE.format(geo=safe_geo)
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": user_agent,
            "Accept": "application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        charset = response.headers.get_content_charset() or "utf-8"
        return response.read().decode(charset, errors="replace")


def summarize_series(points: list[dict[str, Any]]) -> dict[str, Any]:
    complete = [pt for pt in points if not pt.get("is_partial", False)]
    partial_count = len(points) - len(complete)
    usable = complete if complete else points
    if not usable:
        return {
            "points": 0,
            "partial_points_excluded": partial_count,
            "latest": None,
            "latest_date": None,
            "mean": None,
            "max": None,
            "peak_date": None,
            "recent_avg": None,
            "prior_avg": None,
            "momentum_pct": None,
        }

    values = [int(pt["value"]) for pt in usable]
    peak_point = max(usable, key=lambda item: int(item["value"]))
    window = min(4, max(1, len(values) // 2)) if len(values) >= 2 else len(values)
    recent_slice = values[-window:]
    prior_slice = values[-(2 * window) : -window] if len(values) >= 2 * window else values[:-window]
    recent_avg = round(sum(recent_slice) / len(recent_slice), 2)
    prior_avg = round(sum(prior_slice) / len(prior_slice), 2) if prior_slice else None
    if prior_avg is not None and prior_avg > 0:
        momentum_pct: float | None = round(((recent_avg - prior_avg) / prior_avg) * 100.0, 1)
    else:
        momentum_pct = None

    return {
        "points": len(usable),
        "partial_points_excluded": partial_count,
        "latest": values[-1],
        "latest_date": usable[-1]["date"],
        "mean": round(sum(values) / len(values), 2),
        "max": int(peak_point["value"]),
        "peak_date": peak_point["date"],
        "recent_avg": recent_avg,
        "prior_avg": prior_avg,
        "momentum_pct": momentum_pct,
    }


def _to_iso_date(value: Any) -> str:
    if hasattr(value, "isoformat"):
        return str(value.isoformat())
    return str(value)


def _normalize_related_value(value: Any) -> int | str:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return int(round(value))
    text = str(value).strip()
    try:
        return int(text)
    except ValueError:
        return text


class TrendsDiskCache:
    """JSON disk cache for historical Google Trends queries and RSS snapshots."""

    def __init__(self, cache_dir: Path | str = DEFAULT_CACHE_DIR, *, clock_fn: Callable[[], float] = time.time):
        self.cache_dir = Path(cache_dir)
        self._clock_fn = clock_fn
        self.hits = 0
        self.misses = 0
        self.writes = 0

    @staticmethod
    def build_key(namespace: str, params: dict[str, Any]) -> str:
        canonical = json.dumps({"namespace": namespace, "params": params}, sort_keys=True, ensure_ascii=False)
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:20]
        safe_ns = re.sub(r"[^A-Za-z0-9_-]+", "_", namespace).strip("_") or "cache"
        return f"{safe_ns}_{digest}"

    def path_for(self, namespace: str, params: dict[str, Any]) -> Path:
        return self.cache_dir / f"{self.build_key(namespace, params)}.json"

    def get(
        self,
        namespace: str,
        params: dict[str, Any],
        *,
        ttl_seconds: float | None,
        refresh: bool = False,
    ) -> Any | None:
        if refresh:
            self.misses += 1
            return None
        path = self.path_for(namespace, params)
        if not path.is_file():
            self.misses += 1
            return None
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self.misses += 1
            return None
        cached_at = record.get("cached_at")
        if ttl_seconds is not None:
            if not isinstance(cached_at, (int, float)):
                self.misses += 1
                return None
            age = self._clock_fn() - float(cached_at)
            if age > ttl_seconds:
                self.misses += 1
                return None
        self.hits += 1
        return record.get("payload")

    def set(self, namespace: str, params: dict[str, Any], payload: Any) -> Path:
        path = self.path_for(namespace, params)
        record = {
            "namespace": namespace,
            "params": params,
            "cached_at": self._clock_fn(),
            "fetched_at": now_kl_iso(),
            "payload": payload,
        }
        write_json_atomic(record, path)
        self.writes += 1
        return path


class TrendsBackend(Protocol):
    name: str

    def interest_over_time(
        self,
        keywords: list[str],
        *,
        geo: str,
        timeframe: str,
        cat: int,
        gprop: str,
    ) -> dict[str, list[dict[str, Any]]]:
        ...

    def related_queries(
        self,
        keyword: str,
        *,
        geo: str,
        timeframe: str,
        cat: int,
        gprop: str,
    ) -> dict[str, list[dict[str, Any]]]:
        ...


class TrendspyBackend:
    """Pure-HTTP backend backed by community-maintained ``trendspy``."""

    name = "trendspy"

    def __init__(
        self,
        *,
        language: str = "en",
        request_delay: float = DEFAULT_DELAY_MIN,
        client: Any | None = None,
    ):
        self.language = language
        self.request_delay = max(0.0, float(request_delay))
        self._client = client

    def _ensure_client(self) -> Any:
        if self._client is None:
            try:
                module = importlib.import_module("trendspy")
            except ImportError as exc:
                raise RuntimeError(
                    "trendspy is not installed. Run `pip install trendspy` to enable local keyword queries."
                ) from exc
            # Each trendspy.interest_over_time() performs 2 internal HTTP calls (token + timeline),
            # so pass a non-zero request_delay to prevent back-to-back 0ms bursts that trigger 429.
            self._client = module.Trends(
                language=self.language,
                request_delay=self.request_delay,
                max_retries=1,
            )
        return self._client

    def interest_over_time(
        self,
        keywords: list[str],
        *,
        geo: str,
        timeframe: str,
        cat: int,
        gprop: str,
    ) -> dict[str, list[dict[str, Any]]]:
        client = self._ensure_client()
        df = client.interest_over_time(
            keywords,
            timeframe=timeframe,
            geo=geo,
            cat=cat,
            gprop=gprop,
        )
        return _parse_interest_dataframe(df, keywords)

    def related_queries(
        self,
        keyword: str,
        *,
        geo: str,
        timeframe: str,
        cat: int,
        gprop: str,
    ) -> dict[str, list[dict[str, Any]]]:
        client = self._ensure_client()
        raw = client.related_queries(
            keyword,
            timeframe=timeframe,
            geo=geo,
            cat=cat,
            gprop=gprop,
        )
        return _parse_related_queries_mapping(raw)


class TrendspygBackend:
    """Optional compatible backend using ``trendspyg`` in pure-HTTP mode."""

    name = "trendspyg"

    def __init__(self, *, engine: str = "http", module: Any | None = None):
        self.engine = engine
        self._module = module

    def _ensure_module(self) -> Any:
        if self._module is None:
            try:
                self._module = importlib.import_module("trendspyg")
            except ImportError as exc:
                raise RuntimeError(
                    "trendspyg is not installed. Run `pip install trendspyg` to use --backend trendspyg."
                ) from exc
        return self._module

    def interest_over_time(
        self,
        keywords: list[str],
        *,
        geo: str,
        timeframe: str,
        cat: int,
        gprop: str,
    ) -> dict[str, list[dict[str, Any]]]:
        mod = self._ensure_module()
        if len(keywords) == 1:
            kw = keywords[0]
            rows = mod.download_google_trends_interest_over_time(
                kw,
                geo=geo,
                timeframe=timeframe,
                category=cat,
                gprop=gprop,
                output_format="dict",
                max_retries=1,
                cache=False,
                engine=self.engine,
            )
            return {
                kw: [
                    {
                        "date": str(row.get("date", "")),
                        "value": int(row.get("value", 0)),
                        "is_partial": bool(row.get("is_partial", False)),
                    }
                    for row in (rows or [])
                ]
            }

        result = mod.download_google_trends_comparison(
            keywords,
            geo=geo,
            timeframe=timeframe,
            category=cat,
            gprop=gprop,
            output_format="dict",
            include_geo=False,
            max_retries=1,
            cache=False,
            engine=self.engine,
        )
        points = result.get("interest_over_time", []) if isinstance(result, dict) else []
        series_by_kw: dict[str, list[dict[str, Any]]] = {kw: [] for kw in keywords}
        for row in points:
            values_map = row.get("values") or {}
            row_date = str(row.get("date", ""))
            is_partial = bool(row.get("is_partial", False))
            for kw in keywords:
                if kw in values_map:
                    series_by_kw[kw].append(
                        {
                            "date": row_date,
                            "value": int(values_map[kw]),
                            "is_partial": is_partial,
                        }
                    )
        return series_by_kw

    def related_queries(
        self,
        keyword: str,
        *,
        geo: str,
        timeframe: str,
        cat: int,
        gprop: str,
    ) -> dict[str, list[dict[str, Any]]]:
        mod = self._ensure_module()
        data = mod.download_google_trends_explore(
            keyword,
            geo=geo,
            timeframe=timeframe,
            category=cat,
            gprop=gprop,
            include_related=True,
            include_geo=False,
            max_retries=1,
            cache=False,
            engine=self.engine,
        )
        related = data.get("related_queries") if isinstance(data, dict) else {}
        return _parse_related_queries_mapping(related or {})


def _parse_interest_dataframe(df: Any, keywords: list[str]) -> dict[str, list[dict[str, Any]]]:
    series_by_kw: dict[str, list[dict[str, Any]]] = {kw: [] for kw in keywords}
    if df is None or getattr(df, "empty", False):
        return series_by_kw

    columns = list(getattr(df, "columns", []))
    has_partial = "isPartial" in columns
    for idx, row in df.iterrows():
        row_date = _to_iso_date(idx)
        is_partial = bool(row["isPartial"]) if has_partial else False
        for kw in keywords:
            if kw not in columns:
                continue
            raw_val = row[kw]
            try:
                val = int(round(float(raw_val)))
            except (TypeError, ValueError):
                continue
            series_by_kw[kw].append(
                {
                    "date": row_date,
                    "value": val,
                    "is_partial": is_partial,
                }
            )
    return series_by_kw


def _parse_related_table(table: Any) -> list[dict[str, Any]]:
    if table is None:
        return []
    if isinstance(table, list):
        items: list[dict[str, Any]] = []
        for entry in table:
            if not isinstance(entry, dict):
                continue
            query = str(entry.get("query", "")).strip()
            if not query:
                continue
            item: dict[str, Any] = {
                "query": query,
                "value": _normalize_related_value(entry.get("value", "")),
            }
            if entry.get("formatted_value"):
                item["formatted_value"] = str(entry["formatted_value"])
            items.append(item)
        return items

    if getattr(table, "empty", False):
        return []
    if hasattr(table, "to_dict"):
        records = table.to_dict(orient="records")
        return _parse_related_table(records)
    return []


def _parse_related_queries_mapping(raw: Any) -> dict[str, list[dict[str, Any]]]:
    if not isinstance(raw, dict):
        return {"top": [], "rising": []}
    return {
        "top": _parse_related_table(raw.get("top")),
        "rising": _parse_related_table(raw.get("rising")),
    }


def create_trends_backend(
    backend: str = "auto",
    *,
    language: str = "en",
    request_delay: float = DEFAULT_DELAY_MIN,
    trendspyg_engine: str = "http",
) -> TrendsBackend | None:
    if backend not in VALID_BACKENDS:
        raise ValueError(f"backend must be one of {VALID_BACKENDS}, got {backend!r}")
    if trendspyg_engine not in VALID_TRENDSPYG_ENGINES:
        raise ValueError(
            f"trendspyg_engine must be one of {VALID_TRENDSPYG_ENGINES}, got {trendspyg_engine!r}"
        )
    if backend == "rss_only":
        return None
    if backend == "trendspy":
        if importlib.util.find_spec("trendspy") is None:
            raise RuntimeError(
                "trendspy is not installed. Run `pip install trendspy` or switch to --backend rss_only."
            )
        return TrendspyBackend(language=language, request_delay=request_delay)
    if backend == "trendspyg":
        if importlib.util.find_spec("trendspyg") is None:
            raise RuntimeError(
                "trendspyg is not installed. Run `pip install trendspyg` or switch to --backend rss_only."
            )
        return TrendspygBackend(engine=trendspyg_engine)

    # backend == "auto": prefer lightweight pure-HTTP trendspy, fall back to trendspyg
    if importlib.util.find_spec("trendspy") is not None:
        return TrendspyBackend(language=language, request_delay=request_delay)
    if importlib.util.find_spec("trendspyg") is not None:
        return TrendspygBackend(engine=trendspyg_engine)
    return None


@dataclass
class CollectorStats:
    cache_hits: int = 0
    cache_misses: int = 0
    network_requests: int = 0
    rate_limit_errors: int = 0
    rate_limited: bool = False
    total_sleep_seconds: float = 0.0
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "cache_hits": self.cache_hits,
            "cache_misses": self.cache_misses,
            "network_requests": self.network_requests,
            "rate_limit_errors": self.rate_limit_errors,
            "rate_limited": self.rate_limited,
            "total_sleep_seconds": round(self.total_sleep_seconds, 2),
        }


class GoogleTrendsCollector:
    """Rate-limit-friendly local collector combining Google Trends RSS + trendspy/trendspyg."""

    def __init__(
        self,
        *,
        cache_dir: Path | str = DEFAULT_CACHE_DIR,
        backend: str = "auto",
        language: str = "en",
        trendspyg_engine: str = "http",
        batch_size: int = MAX_BATCH_SIZE,
        delay_min: float = DEFAULT_DELAY_MIN,
        delay_max: float = DEFAULT_DELAY_MAX,
        cache_ttl_seconds: float = DEFAULT_CACHE_TTL_SECONDS,
        rss_ttl_seconds: float = DEFAULT_RSS_TTL_SECONDS,
        max_retries: int = DEFAULT_MAX_RETRIES,
        backoff_base: float = DEFAULT_BACKOFF_BASE_SECONDS,
        max_rate_limit_errors: int = DEFAULT_MAX_RATE_LIMIT_ERRORS,
        client: TrendsBackend | None = None,
        rss_fetcher: Callable[[str], str] | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        rng: random.Random | None = None,
        clock_fn: Callable[[], float] = time.time,
    ):
        if not 1 <= batch_size <= MAX_BATCH_SIZE:
            raise ValueError(f"batch_size must be between 1 and {MAX_BATCH_SIZE}")
        if delay_min < 0 or delay_max < delay_min:
            raise ValueError("delay_min must be >= 0 and delay_max must be >= delay_min")
        if max_retries < 0:
            raise ValueError("max_retries must be >= 0")
        if max_rate_limit_errors < 1:
            raise ValueError("max_rate_limit_errors must be >= 1")

        self.cache = TrendsDiskCache(cache_dir, clock_fn=clock_fn)
        self.backend_mode = backend
        internal_delay = max(2.0, float(delay_min)) if delay_min > 0 else 0.0
        self.client = (
            client
            if client is not None
            else create_trends_backend(
                backend,
                language=language,
                request_delay=internal_delay,
                trendspyg_engine=trendspyg_engine,
            )
        )
        self.batch_size = batch_size
        self.delay_min = float(delay_min)
        self.delay_max = float(delay_max)
        self.cache_ttl_seconds = float(cache_ttl_seconds)
        self.rss_ttl_seconds = float(rss_ttl_seconds)
        self.max_retries = int(max_retries)
        self.backoff_base = float(backoff_base)
        self.max_rate_limit_errors = int(max_rate_limit_errors)
        self._rss_fetcher = rss_fetcher or fetch_trends_rss_xml
        self._sleep_fn = sleep_fn
        self._rng = rng or random.Random()
        self.stats = CollectorStats()
        self._made_network_request = False

    def _sync_cache_stats(self) -> None:
        self.stats.cache_hits = self.cache.hits
        self.stats.cache_misses = self.cache.misses

    def _sleep(self, seconds: float) -> None:
        if seconds <= 0:
            return
        self._sleep_fn(seconds)
        self.stats.total_sleep_seconds += seconds

    def _pace_before_network_request(self) -> None:
        if self._made_network_request and self.delay_max > 0:
            jitter = self._rng.uniform(self.delay_min, self.delay_max)
            self._sleep(jitter)
        self._made_network_request = True

    def _call_with_retry(self, operation: Callable[[], Any], *, label: str) -> tuple[Any | None, str | None, bool]:
        """Run an uncached live request with jitter pacing and polite 429 backoff."""
        for attempt in range(self.max_retries + 1):
            self._pace_before_network_request()
            self.stats.network_requests += 1
            try:
                return operation(), None, False
            except Exception as exc:
                if is_rate_limit_error(exc):
                    if attempt < self.max_retries:
                        wait = self.backoff_base * (2**attempt) + self._rng.uniform(0.5, 2.0)
                        self._sleep(wait)
                        continue
                    self.stats.rate_limit_errors += 1
                    self.stats.rate_limited = True
                    msg = f"HTTP 429 / rate limited on {label}: {exc}"
                    self.stats.warnings.append(msg)
                    return None, msg, True
                msg = f"Request failed on {label}: {exc}"
                self.stats.warnings.append(msg)
                return None, msg, False
        return None, f"Exhausted retries on {label}", False

    def _circuit_open(self) -> bool:
        return self.stats.rate_limit_errors >= self.max_rate_limit_errors

    def fetch_rss(self, geo: str = "US", *, refresh: bool = False) -> dict[str, Any]:
        norm_geo = geo.strip().upper() or "US"
        cache_params = {"geo": norm_geo}
        cached = self.cache.get("rss", cache_params, ttl_seconds=self.rss_ttl_seconds, refresh=refresh)
        self._sync_cache_stats()
        if cached is not None:
            annotated = annotate_rss_items(cached)
            return {
                "geo": norm_geo,
                "url": DEFAULT_RSS_URL_TEMPLATE.format(geo=norm_geo),
                "from_cache": True,
                "status": "ok",
                "item_count": len(annotated),
                "items": annotated,
            }

        xml_text, error, rate_limited = self._call_with_retry(
            lambda: self._rss_fetcher(norm_geo),
            label=f"rss:{norm_geo}",
        )
        if error is not None or xml_text is None:
            return {
                "geo": norm_geo,
                "url": DEFAULT_RSS_URL_TEMPLATE.format(geo=norm_geo),
                "from_cache": False,
                "status": "rate_limited" if rate_limited else "error",
                "error": error,
                "item_count": 0,
                "items": [],
            }

        items = parse_trends_rss_xml(xml_text, geo=norm_geo)
        self.cache.set("rss", cache_params, items)
        self._sync_cache_stats()
        return {
            "geo": norm_geo,
            "url": DEFAULT_RSS_URL_TEMPLATE.format(geo=norm_geo),
            "from_cache": False,
            "status": "ok",
            "item_count": len(items),
            "items": items,
        }

    def fetch_interest_over_time(
        self,
        keywords: Iterable[str],
        *,
        geo: str = "US",
        timeframe: str = "today 12-m",
        cat: int = 0,
        gprop: str = "",
        refresh: bool = False,
    ) -> dict[str, Any]:
        batches = batch_keywords(keywords, batch_size=self.batch_size)
        norm_geo = geo.strip().upper()
        ttl_seconds: float | None = (
            None if is_closed_historical_timeframe(timeframe) else self.cache_ttl_seconds
        )

        batch_results: list[dict[str, Any]] = []
        keyword_summaries: dict[str, dict[str, Any]] = {}

        if not batches:
            return {"batches": [], "keywords": {}}

        if self.client is None:
            msg = (
                "No Trends keyword backend available (install `trendspy` or `trendspyg`, "
                "or omit --rss-only to fetch keyword interest)."
            )
            self.stats.warnings.append(msg)
            for batch in batches:
                batch_results.append(
                    {
                        "keywords": batch,
                        "from_cache": False,
                        "status": "skipped_no_backend",
                        "error": msg,
                    }
                )
            return {"batches": batch_results, "keywords": keyword_summaries}

        for batch in batches:
            cache_params = {
                "backend": getattr(self.client, "name", "custom"),
                "keywords": batch,
                "geo": norm_geo,
                "timeframe": timeframe,
                "cat": int(cat),
                "gprop": gprop,
            }
            cached = self.cache.get("interest_over_time", cache_params, ttl_seconds=ttl_seconds, refresh=refresh)
            self._sync_cache_stats()
            if cached is not None:
                batch_results.append(
                    {
                        "keywords": batch,
                        "from_cache": True,
                        "status": "ok",
                    }
                )
                for kw in batch:
                    pts = cached.get(kw, [])
                    keyword_summaries[kw] = {
                        "geo": norm_geo or "WORLDWIDE",
                        "timeframe": timeframe,
                        "from_cache": True,
                        "batch": batch,
                        "summary": summarize_series(pts),
                        "series": pts,
                    }
                continue

            if self._circuit_open():
                batch_results.append(
                    {
                        "keywords": batch,
                        "from_cache": False,
                        "status": "skipped_due_to_rate_limit",
                        "error": "Circuit breaker opened after repeated HTTP 429 responses.",
                    }
                )
                continue

            series_map, error, rate_limited = self._call_with_retry(
                lambda b=batch: self.client.interest_over_time(  # type: ignore[union-attr]
                    b,
                    geo=norm_geo,
                    timeframe=timeframe,
                    cat=int(cat),
                    gprop=gprop,
                ),
                label=f"interest_over_time:{','.join(batch)}",
            )
            if error is not None or series_map is None:
                batch_results.append(
                    {
                        "keywords": batch,
                        "from_cache": False,
                        "status": "rate_limited" if rate_limited else "error",
                        "error": error,
                    }
                )
                continue

            self.cache.set("interest_over_time", cache_params, series_map)
            self._sync_cache_stats()
            batch_results.append(
                {
                    "keywords": batch,
                    "from_cache": False,
                    "status": "ok",
                }
            )
            for kw in batch:
                pts = series_map.get(kw, [])
                keyword_summaries[kw] = {
                    "geo": norm_geo or "WORLDWIDE",
                    "timeframe": timeframe,
                    "from_cache": False,
                    "batch": batch,
                    "summary": summarize_series(pts),
                    "series": pts,
                }

        return {"batches": batch_results, "keywords": keyword_summaries}

    def fetch_related_queries(
        self,
        keywords: Iterable[str],
        *,
        geo: str = "US",
        timeframe: str = "today 12-m",
        cat: int = 0,
        gprop: str = "",
        refresh: bool = False,
    ) -> dict[str, dict[str, Any]]:
        cleaned = normalize_keywords(keywords)
        norm_geo = geo.strip().upper()
        ttl_seconds: float | None = (
            None if is_closed_historical_timeframe(timeframe) else self.cache_ttl_seconds
        )
        results: dict[str, dict[str, Any]] = {}
        if not cleaned:
            return results

        if self.client is None:
            for kw in cleaned:
                results[kw] = {
                    "from_cache": False,
                    "status": "skipped_no_backend",
                    "top": [],
                    "rising": [],
                }
            return results

        for kw in cleaned:
            cache_params = {
                "backend": getattr(self.client, "name", "custom"),
                "keyword": kw,
                "geo": norm_geo,
                "timeframe": timeframe,
                "cat": int(cat),
                "gprop": gprop,
            }
            cached = self.cache.get("related_queries", cache_params, ttl_seconds=ttl_seconds, refresh=refresh)
            self._sync_cache_stats()
            if cached is not None:
                results[kw] = {
                    "from_cache": True,
                    "status": "ok",
                    "top": cached.get("top", []),
                    "rising": cached.get("rising", []),
                }
                continue

            if self._circuit_open():
                results[kw] = {
                    "from_cache": False,
                    "status": "skipped_due_to_rate_limit",
                    "top": [],
                    "rising": [],
                }
                continue

            data, error, rate_limited = self._call_with_retry(
                lambda k=kw: self.client.related_queries(  # type: ignore[union-attr]
                    k,
                    geo=norm_geo,
                    timeframe=timeframe,
                    cat=int(cat),
                    gprop=gprop,
                ),
                label=f"related_queries:{kw}",
            )
            if error is not None or data is None:
                results[kw] = {
                    "from_cache": False,
                    "status": "rate_limited" if rate_limited else "error",
                    "error": error,
                    "top": [],
                    "rising": [],
                }
                continue

            self.cache.set("related_queries", cache_params, data)
            self._sync_cache_stats()
            results[kw] = {
                "from_cache": False,
                "status": "ok",
                "top": data.get("top", []),
                "rising": data.get("rising", []),
            }
        return results

    def fetch_category_trends(
        self,
        categories: Iterable[int],
        *,
        geo: str = "US",
        timeframe: str = "today 3-m",
        gprop: str = "",
        refresh: bool = False,
    ) -> list[dict[str, Any]]:
        """Discover top & rising queries inside Google Trends categories without seed keywords."""
        unique_cats: list[int] = []
        seen: set[int] = set()
        for raw_cat in categories:
            cat_id = int(raw_cat)
            if cat_id in seen:
                continue
            seen.add(cat_id)
            unique_cats.append(cat_id)

        norm_geo = geo.strip().upper()
        ttl_seconds: float | None = (
            None if is_closed_historical_timeframe(timeframe) else self.cache_ttl_seconds
        )
        results: list[dict[str, Any]] = []
        if not unique_cats:
            return results

        if self.client is None:
            msg = (
                "No Trends backend available for category discovery "
                "(install `trendspy` or `trendspyg`, or omit --rss-only)."
            )
            self.stats.warnings.append(msg)
            for cat_id in unique_cats:
                results.append(
                    {
                        "category_id": cat_id,
                        "category_name": KNOWN_CATEGORY_NAMES.get(cat_id, f"Category {cat_id}"),
                        "from_cache": False,
                        "status": "skipped_no_backend",
                        "error": msg,
                        "top": [],
                        "rising": [],
                    }
                )
            return results

        for cat_id in unique_cats:
            cat_name = KNOWN_CATEGORY_NAMES.get(cat_id, f"Category {cat_id}")
            cache_params = {
                "backend": getattr(self.client, "name", "custom"),
                "category_id": cat_id,
                "geo": norm_geo,
                "timeframe": timeframe,
                "gprop": gprop,
            }
            cached = self.cache.get("category_trends", cache_params, ttl_seconds=ttl_seconds, refresh=refresh)
            self._sync_cache_stats()
            if cached is not None:
                results.append(
                    {
                        "category_id": cat_id,
                        "category_name": cat_name,
                        "from_cache": True,
                        "status": "ok",
                        "top": cached.get("top", []),
                        "rising": cached.get("rising", []),
                    }
                )
                continue

            if self._circuit_open():
                results.append(
                    {
                        "category_id": cat_id,
                        "category_name": cat_name,
                        "from_cache": False,
                        "status": "skipped_due_to_rate_limit",
                        "error": "Circuit breaker opened after repeated HTTP 429 responses.",
                        "top": [],
                        "rising": [],
                    }
                )
                continue

            data, error, rate_limited = self._call_with_retry(
                lambda cid=cat_id: self.client.related_queries(  # type: ignore[union-attr]
                    "",
                    geo=norm_geo,
                    timeframe=timeframe,
                    cat=cid,
                    gprop=gprop,
                ),
                label=f"category_trends:{cat_id}({cat_name})",
            )
            if error is not None or data is None:
                results.append(
                    {
                        "category_id": cat_id,
                        "category_name": cat_name,
                        "from_cache": False,
                        "status": "rate_limited" if rate_limited else "error",
                        "error": error,
                        "top": [],
                        "rising": [],
                    }
                )
                continue

            self.cache.set("category_trends", cache_params, data)
            self._sync_cache_stats()
            results.append(
                {
                    "category_id": cat_id,
                    "category_name": cat_name,
                    "from_cache": False,
                    "status": "ok",
                    "top": data.get("top", []),
                    "rising": data.get("rising", []),
                }
            )
        return results

    def collect(
        self,
        *,
        keywords: Iterable[str] = (),
        geo: str = "US",
        explore_geos: Iterable[str] | None = None,
        rss_geos: Iterable[str] = DEFAULT_RSS_GEOS,
        timeframe: str = "today 12-m",
        cat: int = 0,
        gprop: str = "",
        include_rss: bool = True,
        include_related: bool = False,
        discovery_categories: Iterable[int] = (),
        discovery_timeframe: str | None = None,
        refresh: bool = False,
    ) -> dict[str, Any]:
        rss_sections: list[dict[str, Any]] = []
        if include_rss:
            unique_geos = normalize_keywords(rss_geos) or list(DEFAULT_RSS_GEOS)
            for rss_geo in unique_geos:
                rss_sections.append(self.fetch_rss(rss_geo, refresh=refresh))

        if explore_geos is not None:
            raw_explore = [str(g).strip().upper() for g in explore_geos]
            target_geos: list[str] = []
            seen_g: set[str] = set()
            for g in raw_explore:
                if g in seen_g:
                    continue
                seen_g.add(g)
                target_geos.append(g)
            if not target_geos:
                target_geos = [geo.strip().upper()]
        else:
            target_geos = [geo.strip().upper()]

        cat_list = [int(c) for c in discovery_categories]
        effective_discovery_tf = discovery_timeframe or "today 3-m"
        cleaned_keywords = normalize_keywords(keywords)

        regional_explore: dict[str, dict[str, Any]] = {}
        primary_category_section: list[dict[str, Any]] = []
        primary_iot_section: dict[str, Any] = {"batches": [], "keywords": {}}
        primary_related_section: dict[str, dict[str, Any]] = {}

        for idx, target_geo in enumerate(target_geos):
            geo_label = target_geo or "WORLDWIDE"
            cat_sec: list[dict[str, Any]] = []
            if cat_list:
                cat_sec = self.fetch_category_trends(
                    cat_list,
                    geo=target_geo,
                    timeframe=effective_discovery_tf,
                    gprop=gprop,
                    refresh=refresh,
                )

            iot_sec: dict[str, Any] = {"batches": [], "keywords": {}}
            rel_sec: dict[str, dict[str, Any]] = {}
            if cleaned_keywords:
                iot_sec = self.fetch_interest_over_time(
                    cleaned_keywords,
                    geo=target_geo,
                    timeframe=timeframe,
                    cat=cat,
                    gprop=gprop,
                    refresh=refresh,
                )
                if include_related:
                    rel_sec = self.fetch_related_queries(
                        cleaned_keywords,
                        geo=target_geo,
                        timeframe=timeframe,
                        cat=cat,
                        gprop=gprop,
                        refresh=refresh,
                    )

            if idx == 0:
                primary_category_section = cat_sec
                primary_iot_section = iot_sec
                primary_related_section = rel_sec

            if len(target_geos) > 1:
                reg_highlights = build_discover_highlights([], cat_sec, iot_sec, rel_sec)
                regional_explore[geo_label] = {
                    "geo": geo_label,
                    "category_trends": cat_sec,
                    "interest_over_time": iot_sec,
                    "related_queries": rel_sec,
                    "radar_ranked": reg_highlights["radar_ranked"],
                    "related_rising": reg_highlights["related_rising"],
                }

        highlights = build_discover_highlights(
            rss_sections,
            primary_category_section,
            primary_iot_section,
            primary_related_section,
        )
        self._sync_cache_stats()
        primary_geo_label = target_geos[0] or "WORLDWIDE"
        report: dict[str, Any] = {
            "generated_at": now_kl_iso(),
            "backend": getattr(self.client, "name", "rss_only") if self.client is not None else "rss_only",
            "settings": {
                "geo": primary_geo_label,
                "explore_geos": [g or "WORLDWIDE" for g in target_geos],
                "rss_geos": [section["geo"] for section in rss_sections],
                "timeframe": timeframe,
                "cat": int(cat),
                "gprop": gprop,
                "discovery_categories": cat_list,
                "discovery_timeframe": effective_discovery_tf if cat_list else None,
                "batch_size": self.batch_size,
                "delay_range_seconds": [self.delay_min, self.delay_max],
                "cache_dir": str(self.cache.cache_dir),
                "cache_ttl_seconds": self.cache_ttl_seconds,
                "rss_ttl_seconds": self.rss_ttl_seconds,
                "refresh": refresh,
            },
            "stats": self.stats.to_dict(),
            "warnings": list(self.stats.warnings),
            "discover_highlights": highlights,
            "rss": rss_sections,
            "category_trends": primary_category_section,
            "interest_over_time": primary_iot_section,
            "related_queries": primary_related_section,
        }
        if regional_explore:
            report["regional_explore"] = regional_explore
        return report
