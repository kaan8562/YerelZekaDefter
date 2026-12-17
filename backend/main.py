"""FastAPI uygulaması: not listeleme, görüntüleme, dönüştürme ve özetleme."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import file_manager as fm
from ai_service import (
    DEFAULT_MODEL,
    AIService,
    OllamaError,
    OllamaModelNotFoundError,
    OllamaTimeoutError,
    OllamaUnavailableError,
    format_summary_block,
)

FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
DEFAULT_SUMMARY_THRESHOLD = int(os.getenv("SUMMARY_THRESHOLD", "300"))


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.root = fm.get_notes_root()
    app.state.ai = AIService()
    try:
        yield
    finally:
        await app.state.ai.close()


app = FastAPI(title="Yerel AI Not Düzenleyici", version="1.0.0", lifespan=lifespan)

# Vite geliştirme sunucusundan doğrudan erişim için (proxy kullanılmıyorsa).
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


# ---------------------------------------------------------------------------
# Hata eşlemeleri
# ---------------------------------------------------------------------------


@app.exception_handler(OllamaError)
async def ollama_error_handler(_: Request, exc: OllamaError) -> JSONResponse:
    if isinstance(exc, OllamaUnavailableError):
        code = status.HTTP_503_SERVICE_UNAVAILABLE
    elif isinstance(exc, OllamaTimeoutError):
        code = status.HTTP_504_GATEWAY_TIMEOUT
    elif isinstance(exc, OllamaModelNotFoundError):
        code = status.HTTP_424_FAILED_DEPENDENCY
    else:
        code = status.HTTP_502_BAD_GATEWAY
    return JSONResponse(status_code=code, content={"detail": str(exc)})


@app.exception_handler(ValueError)
async def value_error_handler(_: Request, exc: ValueError) -> JSONResponse:
    return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content={"detail": str(exc)})


# ---------------------------------------------------------------------------
# Modeller
# ---------------------------------------------------------------------------

MODEL_PATTERN = r"^[A-Za-z0-9._:/-]{1,100}$"


class ConvertRequest(BaseModel):
    path: str = Field(..., min_length=1, max_length=4096)
    model: str | None = Field(None, pattern=MODEL_PATTERN)
    overwrite: bool = False
    remove_original: bool = False


class SummarizeRequest(BaseModel):
    path: str = Field(..., min_length=1, max_length=4096)
    model: str | None = Field(None, pattern=MODEL_PATTERN)
    threshold: int = Field(DEFAULT_SUMMARY_THRESHOLD, ge=1, le=1_000_000)
    overwrite: bool = False


def conflict(code: str, message: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, detail={"code": code, "message": message})


def root_of(request: Request) -> Path:
    return request.app.state.root


def ai_of(request: Request) -> AIService:
    return request.app.state.ai


# ---------------------------------------------------------------------------
# Uç noktalar
# ---------------------------------------------------------------------------


@app.get("/api/health")
async def health(request: Request, model: str | None = Query(None, pattern=MODEL_PATTERN)) -> dict:
    info = await ai_of(request).health(model)
    return {
        "status": "ok",
        "notes_root": str(root_of(request)),
        "default_model": DEFAULT_MODEL,
        "default_threshold": DEFAULT_SUMMARY_THRESHOLD,
        **info,
    }


@app.get("/api/files")
async def list_files(request: Request, dir: str = Query(..., min_length=1, max_length=4096)) -> dict:
    return fm.list_notes(root_of(request), dir)


@app.get("/api/file")
async def get_file(request: Request, path: str = Query(..., min_length=1, max_length=4096)) -> dict:
    note = fm.resolve_note_for_read(root_of(request), path)
    content = fm.read_text(note)
    return {
        "path": str(note),
        "name": note.name,
        "ext": note.suffix.lower(),
        "content": content,
        "words": fm.count_words(content),
        "has_summary": fm.has_summary(content),
    }


@app.post("/api/convert")
async def convert(request: Request, body: ConvertRequest) -> dict:
    root = root_of(request)
    source = fm.resolve_note_for_read(root, body.path)
    if source.suffix.lower() != ".txt":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Yalnızca .txt dosyaları dönüştürülebilir.")

    target = fm.resolve_safe_path(root, source.with_suffix(".md"))
    if target.exists() and not body.overwrite:
        raise conflict("MD_EXISTS", f"'{target.name}' zaten var. Üzerine yazılsın mı?")

    original = fm.read_text(source)
    if not original.strip():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Dosya boş, dönüştürülecek içerik yok.")

    # İşlemden önce orijinali yedekle.
    backup = fm.backup_file(root, source)
    target_backup = fm.backup_file(root, target) if target.exists() else None

    markdown = await ai_of(request).convert_to_markdown(original, body.model)

    if fm.read_text(source) != original:
        raise conflict("SOURCE_CHANGED", "Dosya işlem sırasında değişti; tekrar deneyin.")

    written = fm.write_text_atomic(root, target, markdown)
    removed = False
    if body.remove_original:
        source.unlink()
        removed = True

    return {
        "status": "converted",
        "path": str(written),
        "backup": str(backup),
        "target_backup": str(target_backup) if target_backup else None,
        "original_removed": removed,
        "words": fm.count_words(markdown),
    }


@app.post("/api/summarize")
async def summarize(request: Request, body: SummarizeRequest) -> dict:
    root = root_of(request)
    note = fm.resolve_note_for_read(root, body.path)
    original = fm.read_text(note)

    existing = fm.has_summary(original)
    if existing and not body.overwrite:
        raise conflict("SUMMARY_EXISTS", "Bu notun başında zaten bir özet var. Yenisiyle değiştirilsin mi?")

    content = fm.strip_summary(original) if existing else original
    content = content.lstrip("﻿")
    words = fm.count_words(content)
    if words <= body.threshold:
        return {
            "status": "skipped",
            "path": str(note),
            "words": words,
            "threshold": body.threshold,
            "message": f"Not {words} kelime; eşik ({body.threshold}) aşılmadığı için özet eklenmedi.",
        }

    backup = fm.backup_file(root, note)
    bullets, chunk_count = await ai_of(request).summarize(content, body.model)

    if fm.read_text(note) != original:
        raise conflict("SOURCE_CHANGED", "Dosya işlem sırasında değişti; tekrar deneyin.")

    new_content = f"{format_summary_block(bullets)}\n\n{content.lstrip()}"
    fm.write_text_atomic(root, note, new_content)
    return {
        "status": "summarized",
        "path": str(note),
        "backup": str(backup),
        "words": words,
        "chunks": chunk_count,
        "summary": bullets,
        "replaced": existing,
    }


# ---------------------------------------------------------------------------
# Derlenmiş frontend (npm run build sonrası)
# ---------------------------------------------------------------------------

if FRONTEND_DIST.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")
else:

    @app.get("/")
    async def frontend_missing() -> JSONResponse:
        return JSONResponse(
            {
                "message": "Frontend derlenmemiş. `cd frontend && npm install && npm run build` çalıştırın "
                "veya geliştirme için `npm run dev` ile http://localhost:5173 adresini açın."
            }
        )
