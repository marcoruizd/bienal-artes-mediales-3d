"""Backend FastAPI para Vercel (serverless) y ejecución local."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, Response
from pydantic import BaseModel

from core.context import fetch_hashtag_context, split_hashtag_words
from core.scraper import capture_all_regions
from core.selector import load_concepts, map_hashtag_to_concept, recommend_concepts, select_winning_trend
from core.storage import StorageBackend

SVGS_DIR = BASE_DIR / "assets" / "svgs"
PUBLIC_DIR = BASE_DIR / "public"
VALID_REGIONS = ("mundo", "latam", "chile", "santiago")

app = FastAPI(title="Bienal 18 — Capturador Hashtags -> Molde 3D", version="0.2.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def verify_cron_secret(authorization: str | None = Header(default=None)) -> None:
    secret = os.environ.get("CRON_SECRET")
    if not secret:
        return
    if authorization != f"Bearer {secret}":
        raise HTTPException(status_code=401, detail="Unauthorized")


def _enrich_and_save_winner(store: StorageBackend, winner: dict[str, Any]) -> dict[str, Any]:
    ctx = fetch_hashtag_context(winner["hashtag"], region=winner.get("region", "chile"))
    concept = map_hashtag_to_concept(winner["hashtag"], context_text=ctx["context_text"])
    return store.insert_daily_piece(
        {
            **winner,
            **concept,
            "context_synopsis": ctx["synopsis"],
            "context_sources": ctx["sources"],
        }
    )


@app.get("/api/health")
def health() -> dict[str, Any]:
    store = StorageBackend()
    return {"ok": True, "backend": store.backend_name}


@app.get("/api/capture")
@app.post("/api/capture")
def run_capture(_: None = Depends(verify_cron_secret)) -> dict[str, Any]:
    store = StorageBackend()
    rows, errors = capture_all_regions(limit_per_region=15)
    inserted = store.insert_captures(rows)
    return {
        "ok": True,
        "backend": store.backend_name,
        "inserted": inserted,
        "errors": errors,
    }


@app.get("/api/select-daily")
@app.post("/api/select-daily")
def run_select_daily(_: None = Depends(verify_cron_secret)) -> dict[str, Any]:
    store = StorageBackend()
    captures = store.get_recent_captures(hours=24, limit=400)
    if not captures:
        rows, _ = capture_all_regions(limit_per_region=15)
        store.insert_captures(rows)
        captures = rows

    recent_pieces = store.get_recent_pieces(limit=10)
    winner = select_winning_trend(captures, recent_pieces)
    if not winner:
        raise HTTPException(status_code=503, detail="No se pudieron obtener tendencias.")

    saved = _enrich_and_save_winner(store, winner)
    return {"ok": True, "backend": store.backend_name, "piece": saved}


@app.get("/api/cron-daily")
def cron_daily(_: None = Depends(verify_cron_secret)) -> dict[str, Any]:
    """Ejecución diaria de Vercel Cron: captura fresca + contexto + pieza del día."""
    store = StorageBackend()
    rows, errors = capture_all_regions(limit_per_region=15)
    inserted = store.insert_captures(rows)
    captures = store.get_recent_captures(hours=24, limit=400) or rows
    recent_pieces = store.get_recent_pieces(limit=10)
    winner = select_winning_trend(captures, recent_pieces)
    saved = _enrich_and_save_winner(store, winner) if winner else None
    return {
        "ok": True,
        "backend": store.backend_name,
        "inserted": inserted,
        "piece": saved,
        "errors": errors,
    }


@app.get("/api/context")
def get_context(hashtag: str, region: str = "chile") -> dict[str, Any]:
    ctx = fetch_hashtag_context(hashtag, region=region)
    rec = recommend_concepts(hashtag, context_text=ctx["context_text"])
    return {"ok": True, **ctx, "recommended": rec["recommended"]}


@app.get("/api/concepts")
def get_concepts(hashtag: str = "", region: str = "chile", context: str = "") -> dict[str, Any]:
    """Devuelve íconos recomendados usando hashtag + contexto web, además del catálogo completo."""
    ctx_text = context
    if hashtag and not ctx_text:
        ctx_text = fetch_hashtag_context(hashtag, region=region).get("context_text", "")
    rec = recommend_concepts(hashtag or "#bienal", context_text=ctx_text)
    return {"ok": True, **rec}


class SelectPieceRequest(BaseModel):
    hashtag: str
    region: str = "santiago"
    concept_slug: str | None = None
    context_synopsis: str | None = None
    context_sources: list[dict[str, Any]] | None = None
    score: float = 100.0


@app.post("/api/select-piece")
def select_custom_piece(body: SelectPieceRequest) -> dict[str, Any]:
    """Selecciona un hashtag desde la interfaz, extrae su sinopsis web y asigna o actualiza su ícono."""
    store = StorageBackend()
    safe_region = body.region if body.region in VALID_REGIONS else "santiago"

    if body.context_synopsis:
        synopsis = body.context_synopsis
        sources = body.context_sources or []
        ctx_text = synopsis
    else:
        ctx = fetch_hashtag_context(body.hashtag, region=safe_region)
        synopsis = ctx["synopsis"]
        sources = ctx["sources"]
        ctx_text = ctx["context_text"]

    catalog = load_concepts()["concepts"]
    chosen = next((c for c in catalog if c["slug"] == body.concept_slug), None)

    if chosen:
        concept = {
            "concept_slug": chosen["slug"],
            "concept_label": chosen["label"],
            "svg_filename": chosen["svg"],
        }
        reasons = ["Selección manual de ícono", "Concepto informado por contexto web"]
    else:
        concept = map_hashtag_to_concept(body.hashtag, context_text=ctx_text)
        reasons = ["Selección en interfaz", "Concepto inferido desde contexto web"]

    saved = store.insert_daily_piece(
        {
            "hashtag": body.hashtag,
            "region": safe_region,
            "score": body.score,
            "reasons": reasons,
            "context_synopsis": synopsis,
            "context_sources": sources,
            **concept,
        }
    )

    svg_file = SVGS_DIR / saved["svg_filename"]
    svg_content = svg_file.read_text(encoding="utf-8") if svg_file.exists() else None
    rec = recommend_concepts(saved["hashtag"], context_text=ctx_text)

    return {
        "ok": True,
        "piece": saved,
        "svg_content": svg_content,
        "recommended": rec["recommended"],
    }


@app.get("/api/latest")
def get_latest() -> dict[str, Any]:
    store = StorageBackend()
    pieces = store.get_recent_pieces(limit=7)
    captures = store.get_recent_captures(hours=24, limit=300)

    by_region: dict[str, list[dict[str, Any]]] = {reg: [] for reg in VALID_REGIONS}
    seen: dict[str, set[str]] = {reg: set() for reg in VALID_REGIONS}
    for row in captures:
        reg = row.get("region", "chile")
        tag = row.get("hashtag", "")
        if reg in by_region and tag not in seen[reg] and len(by_region[reg]) < 10:
            seen[reg].add(tag)
            by_region[reg].append(row)

    latest_piece = pieces[0] if pieces else None
    svg_content = None
    if latest_piece:
        svg_file = SVGS_DIR / latest_piece["svg_filename"]
        if svg_file.exists():
            svg_content = svg_file.read_text(encoding="utf-8")

    return {
        "ok": True,
        "backend": store.backend_name,
        "latest_piece": latest_piece,
        "history": pieces,
        "trends_by_region": by_region,
        "svg_content": svg_content,
    }


@app.get("/api/svg/{filename}")
def get_svg(filename: str) -> Response:
    safe_name = Path(filename).name
    path = SVGS_DIR / safe_name
    if not path.exists() or path.suffix.lower() != ".svg":
        raise HTTPException(status_code=404, detail="SVG no encontrado")
    return Response(content=path.read_text(encoding="utf-8"), media_type="image/svg+xml")


def _read_snippet(rel_path: str, start_line: int, end_line: int) -> list[dict[str, Any]]:
    file_path = BASE_DIR / rel_path
    if not file_path.exists():
        return []
    lines = file_path.read_text(encoding="utf-8").splitlines()
    slice_lines = lines[max(0, start_line - 1) : end_line]
    return [{"num": start_line + idx, "text": txt} for idx, txt in enumerate(slice_lines)]


@app.get("/api/code-telemetry")
def code_telemetry() -> dict[str, Any]:
    """Entrega fragmentos reales del código Python y el último evento procesado para Pantalla 3."""
    store = StorageBackend()
    pieces = store.get_recent_pieces(limit=5)
    captures = store.get_recent_captures(hours=24, limit=60)
    latest_piece = pieces[0] if pieces else None

    svg_content = ""
    tokens: list[str] = []
    if latest_piece:
        svg_path = SVGS_DIR / latest_piece["svg_filename"]
        if svg_path.exists():
            svg_content = svg_path.read_text(encoding="utf-8")
        tokens = split_hashtag_words(latest_piece["hashtag"]).lower().split()

    snippets = {
        "scraper": _read_snippet("core/scraper.py", 50, 82),
        "context": _read_snippet("core/context.py", 95, 134),
        "selector": _read_snippet("core/selector.py", 46, 86),
    }

    return {
        "ok": True,
        "backend": store.backend_name,
        "latest_piece": latest_piece,
        "recent_captures_sample": captures[:12],
        "tokens": tokens,
        "svg_content": svg_content,
        "snippets": snippets,
    }


@app.get("/pantalla-codigo", response_class=HTMLResponse)
def pantalla_codigo_page() -> Any:
    path = PUBLIC_DIR / "pantalla-codigo.html"
    if not path.exists():
        raise HTTPException(status_code=404, detail="pantalla-codigo.html no encontrada")
    return FileResponse(path)


@app.get("/pantalla-3d", response_class=HTMLResponse)
def pantalla_3d_page() -> Any:
    path = PUBLIC_DIR / "pantalla-3d.html"
    if not path.exists():
        raise HTTPException(status_code=404, detail="pantalla-3d.html no encontrada")
    return FileResponse(path)


@app.get("/", response_class=HTMLResponse)
def index_page() -> Any:
    index_path = PUBLIC_DIR / "index.html"
    if not index_path.exists():
        return HTMLResponse("<h1>Prototipo Bienal</h1>")
    return FileResponse(index_path)
