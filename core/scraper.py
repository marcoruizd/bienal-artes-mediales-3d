"""Extracción gratuita y open source de trending topics (Mundo, Latinoamérica, Chile, Santiago)."""

from __future__ import annotations

import unicodedata
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

import requests
from bs4 import BeautifulSoup

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

TRENDS24_URLS: dict[str, str] = {
    "mundo": "https://trends24.in/",
    "chile": "https://trends24.in/chile/",
    "santiago": "https://trends24.in/chile/santiago/",
}

LATAM_SOURCES: dict[str, str] = {
    "argentina": "https://trends24.in/argentina/",
    "mexico": "https://trends24.in/mexico/",
    "colombia": "https://trends24.in/colombia/",
    "chile": "https://trends24.in/chile/",
}


def normalize_hashtag(raw_text: str) -> str:
    """Formatea un tópico o etiqueta como hashtag limpio sin espacios."""
    text = raw_text.strip()
    if not text:
        return ""
    if text.startswith("#"):
        return "#" + "".join(text[1:].split())
    return "#" + "".join(text.split())


def _strip_key(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch)).lower()


def _format_tweet_count(raw_count: str, data_count: str) -> str:
    """Normaliza el volumen de publicaciones/posts en X (nunca queda vacío)."""
    if data_count and data_count.isdigit():
        n = int(data_count)
        if n >= 1_000_000:
            return f"{n / 1_000_000:.1f}M"
        if n >= 1_000:
            return f"{round(n / 1_000)}K" if n >= 10_000 else f"{n / 1_000:.1f}K"
        return str(n)
    if raw_count:
        return raw_count
    return "<10K"


def _parse_trends24_url(url: str, region: str, limit: int = 15, timeout: int = 12) -> list[dict[str, Any]]:
    resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
    resp.raise_for_status()
    html = resp.content.decode("utf-8", errors="replace")

    soup = BeautifulSoup(html, "html.parser")
    container = soup.select_one("div.list-container")
    items = container.select("ol.trend-card__list li") if container else soup.select("ol.trend-card__list li")

    now_iso = datetime.now(timezone.utc).isoformat()
    results: list[dict[str, Any]] = []
    for idx, li in enumerate(items[:limit], start=1):
        link = li.select_one("a.trend-link") or li.find("a")
        raw_text = (link.get_text(strip=True) if link else li.get_text(strip=True)).strip()
        if not raw_text:
            continue

        count_el = li.select_one(".tweet-count")
        raw_count = count_el.get_text(strip=True) if count_el else ""
        data_count = (count_el.get("data-count") or "").strip() if count_el else ""
        tweet_count = _format_tweet_count(raw_count, data_count)

        results.append(
            {
                "captured_at": now_iso,
                "region": region,
                "hashtag": normalize_hashtag(raw_text),
                "raw_text": raw_text,
                "rank": idx,
                "tweet_count": tweet_count,
                "source": "trends24",
            }
        )
    return results


def scrape_trends24(region: str, limit: int = 15, timeout: int = 12) -> list[dict[str, Any]]:
    """Extrae el bloque horario más reciente desde trends24.in para una región."""
    return _parse_trends24_url(TRENDS24_URLS[region], region=region, limit=limit, timeout=timeout)


def scrape_latam(limit: int = 15, timeout: int = 12) -> list[dict[str, Any]]:
    """Genera un filtro agregado de Latinoamérica combinando Argentina, México, Colombia y Chile."""
    bucket: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "hashtag": "",
            "raw_text": "",
            "countries": set(),
            "best_rank": 99,
            "max_count_num": 0,
            "best_count_str": "<10K",
            "score": 0.0,
        }
    )

    for country, url in LATAM_SOURCES.items():
        try:
            rows = _parse_trends24_url(url, region=country, limit=20, timeout=timeout)
        except Exception:
            continue
        for r in rows:
            key = _strip_key(r["hashtag"])
            entry = bucket[key]
            if not entry["hashtag"]:
                entry["hashtag"] = r["hashtag"]
                entry["raw_text"] = r["raw_text"]
            entry["countries"].add(country)
            entry["best_rank"] = min(entry["best_rank"], int(r["rank"]))
            entry["score"] += (21 - int(r["rank"]))

            cnt = r["tweet_count"]
            num = 0
            if cnt.endswith("M"):
                num = int(float(cnt[:-1]) * 1_000_000)
            elif cnt.endswith("K") and not cnt.startswith("<"):
                num = int(float(cnt[:-1]) * 1_000)
            if num > entry["max_count_num"]:
                entry["max_count_num"] = num
                entry["best_count_str"] = cnt

    ranked = sorted(
        bucket.values(),
        key=lambda e: (len(e["countries"]), e["score"], e["max_count_num"]),
        reverse=True,
    )

    now_iso = datetime.now(timezone.utc).isoformat()
    out: list[dict[str, Any]] = []
    for idx, item in enumerate(ranked[:limit], start=1):
        out.append(
            {
                "captured_at": now_iso,
                "region": "latam",
                "hashtag": item["hashtag"],
                "raw_text": item["raw_text"],
                "rank": idx,
                "tweet_count": item["best_count_str"],
                "source": "trends24_latam",
            }
        )
    return out


def scrape_google_trends_cl(limit: int = 10, timeout: int = 12) -> list[dict[str, Any]]:
    """Respaldo oficial RSS de Google Trends Chile si falla Trends24."""
    url = "https://trends.google.com/trending/rss?geo=CL"
    resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
    resp.raise_for_status()
    xml_text = resp.content.decode("utf-8", errors="replace")

    root = ET.fromstring(xml_text)
    now_iso = datetime.now(timezone.utc).isoformat()
    results: list[dict[str, Any]] = []
    for idx, item in enumerate(root.findall(".//item")[:limit], start=1):
        title_el = item.find("title")
        if title_el is None or not title_el.text:
            continue
        raw_text = title_el.text.strip()
        results.append(
            {
                "captured_at": now_iso,
                "region": "chile",
                "hashtag": normalize_hashtag(raw_text),
                "raw_text": raw_text,
                "rank": idx,
                "tweet_count": "RSS",
                "source": "google_trends_rss",
            }
        )
    return results


def capture_all_regions(limit_per_region: int = 15) -> tuple[list[dict[str, Any]], list[str]]:
    """Captura Mundo, Latinoamérica, Chile y Santiago."""
    all_rows: list[dict[str, Any]] = []
    errors: list[str] = []

    for region in ("mundo", "chile", "santiago"):
        try:
            all_rows.extend(scrape_trends24(region, limit=limit_per_region))
        except Exception as exc:
            errors.append(f"trends24:{region}: {exc}")
            if region == "chile":
                try:
                    all_rows.extend(scrape_google_trends_cl(limit=10))
                except Exception as fb_exc:
                    errors.append(f"google_trends_rss:chile: {fb_exc}")

    try:
        all_rows.extend(scrape_latam(limit=limit_per_region))
    except Exception as exc:
        errors.append(f"trends24:latam: {exc}")

    return all_rows, errors
