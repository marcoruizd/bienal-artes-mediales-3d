"""Motor de relevancia diaria y mapeo temático por tokens + contexto web."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections import defaultdict
from pathlib import Path
from typing import Any

from core.context import split_hashtag_words, strip_broadcast_noise

BASE_DIR = Path(__file__).resolve().parent.parent
CONCEPTS_PATH = BASE_DIR / "assets" / "concepts.json"
SVGS_DIR = BASE_DIR / "assets" / "svgs"


def _strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch)).lower()


def _tokenize(text: str) -> list[str]:
    clean = _strip_accents(text)
    return re.findall(r"[a-z0-9]+", clean)


def _match_keywords(tokens: list[str], norm_phrase: str, keywords: list[str]) -> list[str]:
    """Coincidencia por palabra completa o raíz (>=5 letras), evitando falsos positivos como 'ver' en 'river'."""
    token_set = set(tokens)
    matched: list[str] = []
    for kw in keywords:
        kw_norm = _strip_accents(kw)
        if " " in kw_norm:
            if re.search(rf"\b{re.escape(kw_norm)}\b", norm_phrase):
                matched.append(kw)
        elif kw_norm in token_set:
            matched.append(kw)
        elif len(kw_norm) >= 5 and any(tok.startswith(kw_norm) for tok in tokens):
            matched.append(kw)
    return matched


def load_concepts() -> dict[str, Any]:
    with open(CONCEPTS_PATH, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _read_svg(filename: str) -> str:
    path = SVGS_DIR / filename
    return path.read_text(encoding="utf-8") if path.exists() else ""


def recommend_concepts(hashtag: str, context_text: str = "", top_k: int = 4) -> dict[str, Any]:
    """Recomienda íconos cuya temática coincida con el hashtag y su sinopsis web."""
    catalog = load_concepts()
    concepts = catalog["concepts"]
    by_slug = {c["slug"]: c for c in concepts}

    # Separa CamelCase del hashtag para tokenizar (#MasterChefEliminacion -> master chef eliminacion)
    tag_words = split_hashtag_words(hashtag)
    tag_tokens = _tokenize(tag_words) + _tokenize(hashtag)
    tag_phrase = _strip_accents(tag_words)

    clean_ctx = strip_broadcast_noise(context_text)
    ctx_tokens = _tokenize(clean_ctx)
    ctx_phrase = _strip_accents(clean_ctx)

    digest = int(hashlib.sha256(_strip_accents(hashtag).encode("utf-8")).hexdigest(), 16)

    scores: dict[str, float] = {}
    reasons: dict[str, str] = {}

    for concept in concepts:
        slug = concept["slug"]
        kws = concept.get("keywords", [])
        tag_hits = _match_keywords(tag_tokens, tag_phrase, kws)
        ctx_hits = [k for k in _match_keywords(ctx_tokens, ctx_phrase, kws) if k not in tag_hits]

        if tag_hits or ctx_hits:
            score = 130.0 * len(tag_hits) + 75.0 * len(ctx_hits)
            parts = []
            if tag_hits:
                parts.append(f"Hashtag: {', '.join(tag_hits[:2])}")
            if ctx_hits:
                parts.append(f"Contexto: {', '.join(ctx_hits[:3])}")
            reasons[slug] = " · ".join(parts)
            scores[slug] = score
        else:
            scores[slug] = 0.0
            reasons[slug] = ""

    # Propagar afinidad tematica hacia los conceptos relacionados del mejor match
    direct_winners = sorted(
        [(slug, sc) for slug, sc in scores.items() if sc > 0],
        key=lambda x: x[1],
        reverse=True,
    )
    if direct_winners:
        top_slug, top_sc = direct_winners[0]
        top_concept = by_slug[top_slug]
        for idx, rel_slug in enumerate(top_concept.get("related", [])):
            if rel_slug in scores and scores[rel_slug] == 0:
                scores[rel_slug] = max(40.0, top_sc * (0.45 - idx * 0.08))
                reasons[rel_slug] = f"Afín a «{top_concept['label'].split('/')[0].strip()}»"
    else:
        default_slug = catalog.get("default_slug", "grieta")
        scores[default_slug] = 50.0
        reasons[default_slug] = "Arquetipo curatorial (grieta)"
        alt = concepts[digest % len(concepts)]["slug"]
        if alt != default_slug:
            scores[alt] = 35.0
            reasons[alt] = "Afinidad simbólica"

    ranked = sorted(
        concepts,
        key=lambda c: (scores[c["slug"]], 1 if c["slug"] == catalog.get("default_slug") else 0),
        reverse=True,
    )

    recommended = [
        {
            "slug": c["slug"],
            "label": c["label"],
            "svg": c["svg"],
            "reason": reasons[c["slug"]] or "Relacionado al contexto",
            "svg_content": _read_svg(c["svg"]),
        }
        for c in ranked[:top_k]
    ]

    all_concepts = [
        {
            "slug": c["slug"],
            "label": c["label"],
            "svg": c["svg"],
            "keywords": c.get("keywords", []),
            "svg_content": _read_svg(c["svg"]),
        }
        for c in concepts
    ]

    return {"recommended": recommended, "all_concepts": all_concepts}


def map_hashtag_to_concept(hashtag: str, context_text: str = "") -> dict[str, str]:
    """Selecciona el mejor concepto visual usando el hashtag y su contexto web."""
    top = recommend_concepts(hashtag, context_text=context_text, top_k=1)["recommended"][0]
    return {
        "concept_slug": top["slug"],
        "concept_label": top["label"],
        "svg_filename": top["svg"],
    }


def select_winning_trend(
    captures: list[dict[str, Any]],
    recent_pieces: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Puntúa las tendencias recientes priorizando hashtags reales, rango, persistencia y cruce regional."""
    if not captures:
        return None

    recent_tags = {_strip_accents(p["hashtag"]) for p in recent_pieces[:7]}
    grouped: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "hashtag": "",
            "raw_text": "",
            "best_rank": 99,
            "regions": set(),
            "hits": 0,
            "is_explicit_hashtag": False,
        }
    )

    for row in captures:
        key = _strip_accents(row["hashtag"])
        entry = grouped[key]
        if not entry["hashtag"]:
            entry["hashtag"] = row["hashtag"]
            entry["raw_text"] = row["raw_text"]
        entry["best_rank"] = min(entry["best_rank"], int(row["rank"]))
        entry["regions"].add(row["region"])
        entry["hits"] += 1
        if str(row["raw_text"]).strip().startswith("#"):
            entry["is_explicit_hashtag"] = True

    candidates: list[dict[str, Any]] = []
    for key, entry in grouped.items():
        if key in recent_tags:
            continue
        score = 0.0
        reasons: list[str] = []

        rank_pts = max(0, 20 - entry["best_rank"]) * 2.5
        score += rank_pts
        reasons.append(f"Top #{entry['best_rank']}")

        if entry["is_explicit_hashtag"]:
            score += 18.0
            reasons.append("Hashtag explícito (#)")

        if len(entry["regions"]) > 1:
            score += 15.0 * (len(entry["regions"]) - 1)
            reasons.append(f"Presente en {', '.join(sorted(entry['regions']))}")
        elif "santiago" in entry["regions"]:
            score += 8.0
            reasons.append("Tendencia local Santiago")
        elif "chile" in entry["regions"]:
            score += 6.0
            reasons.append("Tendencia nacional Chile")
        elif "latam" in entry["regions"]:
            score += 5.0
            reasons.append("Tendencia Latinoamérica")

        persistence_pts = min(entry["hits"], 12) * 2.0
        score += persistence_pts
        if entry["hits"] > 1:
            reasons.append(f"{entry['hits']} registros recientes")

        if "santiago" in entry["regions"]:
            primary_region = "santiago"
        elif "chile" in entry["regions"]:
            primary_region = "chile"
        elif "latam" in entry["regions"]:
            primary_region = "latam"
        else:
            primary_region = "mundo"

        candidates.append(
            {
                "hashtag": entry["hashtag"],
                "region": primary_region,
                "score": round(score, 1),
                "reasons": reasons,
            }
        )

    if not candidates:
        return select_winning_trend(captures, [])

    candidates.sort(key=lambda item: item["score"], reverse=True)
    return candidates[0]
