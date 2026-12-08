"""Extractor gratuito de contexto web (sinopsis estilo Netflix) para hashtags."""

from __future__ import annotations

import re
import urllib.parse
import xml.etree.ElementTree as ET
from typing import Any

import requests

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

# Frases de ruido de transmision televisiva/SEO que ensucian la tematica real
MEDIA_NOISE_PATTERNS = [
    r"\bd[oó]nde ver\b",
    r"\ba qu[eé] hora\b",
    r"\bqu[eé] canal\b",
    r"\ben vivo\b",
    r"\bonline gratis\b",
    r"\bpor tv\b",
    r"\bminuto a minuto\b",
    r"\bver por internet\b",
    r"\btransmisi[oó]n\b",
]


def split_hashtag_words(hashtag: str) -> str:
    """Convierte '#MasterChefEliminación' en 'Master Chef Eliminación'."""
    clean = hashtag.lstrip("#").strip()
    if not clean:
        return ""
    spaced = re.sub(r"([a-záéíóúñ])([A-ZÁÉÍÓÚÑ])", r"\1 \2", clean)
    spaced = re.sub(r"([A-Za-zÁÉÍÓÚáéíóúñÑ])(\d+)", r"\1 \2", spaced)
    spaced = spaced.replace("_", " ").replace("-", " ")
    return " ".join(spaced.split())


def strip_broadcast_noise(text: str) -> str:
    """Elimina frases sobre el medio de transmision para priorizar la tematica de fondo."""
    cleaned = text
    for pat in MEDIA_NOISE_PATTERNS:
        cleaned = re.sub(pat, " ", cleaned, flags=re.IGNORECASE)
    return " ".join(cleaned.split())


def _clean_headline(title: str) -> tuple[str, str]:
    parts = title.rsplit(" - ", 1)
    if len(parts) == 2:
        return parts[0].strip(), parts[1].strip()
    return title.strip(), "Noticias"


def _query_google_news(query: str, lang: str = "es-419", country: str = "CL", limit: int = 6) -> list[dict[str, str]]:
    encoded = urllib.parse.quote(query)
    url = f"https://news.google.com/rss/search?q={encoded}&hl={lang}&gl={country}&ceid={country}:{lang}"
    resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=8)
    resp.raise_for_status()
    xml_text = resp.content.decode("utf-8", errors="replace")
    root = ET.fromstring(xml_text)

    items: list[dict[str, str]] = []
    for item in root.findall(".//item")[:limit]:
        raw_title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        pub_date = (item.findtext("pubDate") or "").strip()
        if not raw_title:
            continue
        headline, source = _clean_headline(raw_title)
        items.append({"headline": headline, "source": source, "url": link, "date": pub_date})
    return items


def _query_wikipedia_es(query: str) -> str:
    try:
        resp = requests.get(
            "https://es.wikipedia.org/w/api.php",
            params={
                "action": "opensearch",
                "search": query,
                "limit": 1,
                "namespace": 0,
                "format": "json",
            },
            headers={"User-Agent": USER_AGENT},
            timeout=6,
        )
        resp.raise_for_status()
        data = resp.json()
        if isinstance(data, list) and len(data) >= 3 and data[2]:
            return str(data[2][0]).strip()
    except Exception:
        pass
    return ""


def _pick_informative_items(items: list[dict[str, str]]) -> list[dict[str, str]]:
    """Prioriza titulares con contenido informativo sobre notas SEO tipo 'donde ver en vivo'."""
    def is_seo_guide(h: str) -> bool:
        low = h.lower()
        return any(k in low for k in ("dónde ver", "donde ver", "a qué hora", "qué canal", "que canal"))

    informative = [it for it in items if not is_seo_guide(it["headline"])]
    others = [it for it in items if is_seo_guide(it["headline"])]
    return (informative + others)[:3]


def fetch_hashtag_context(hashtag: str, region: str = "chile") -> dict[str, Any]:
    """Obtiene una sinopsis breve del tema del hashtag + texto temático limpio."""
    query_base = split_hashtag_words(hashtag)
    if not query_base:
        return {"synopsis": "Sin contexto disponible.", "sources": [], "context_text": ""}

    news_items: list[dict[str, str]] = []
    try:
        if region in ("chile", "santiago"):
            news_items = _query_google_news(f"{query_base} Chile", lang="es-419", country="CL", limit=6)
        elif region == "latam":
            news_items = _query_google_news(query_base, lang="es-419", country="AR", limit=6)

        if not news_items:
            news_items = _query_google_news(query_base, lang="es-419", country="CL", limit=6)
        if not news_items:
            news_items = _query_google_news(query_base, lang="en", country="US", limit=6)
    except Exception:
        news_items = []

    if news_items:
        best = _pick_informative_items(news_items)
        headlines = [it["headline"] for it in best]
        if len(headlines) == 1:
            synopsis = f"{headlines[0]}."
        else:
            synopsis = f"{headlines[0]}. Además: {headlines[1]}."
        if len(synopsis) > 320:
            synopsis = synopsis[:317].rstrip() + "..."
        raw_ctx = " ".join(headlines)
        return {
            "synopsis": synopsis,
            "sources": best,
            "context_text": strip_broadcast_noise(raw_ctx),
        }

    wiki_desc = _query_wikipedia_es(query_base)
    if wiki_desc:
        return {
            "synopsis": wiki_desc,
            "sources": [{"headline": f"Wikipedia: {query_base}", "source": "Wikipedia", "url": ""}],
            "context_text": strip_broadcast_noise(wiki_desc),
        }

    return {
        "synopsis": f"Tendencia activa sobre «{query_base}» sin notas de prensa indexadas aún; representa conversación orgánica en tiempo real en X.",
        "sources": [],
        "context_text": query_base,
    }
