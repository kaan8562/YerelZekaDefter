"""Güvenli dosya işlemleri.

Tüm dosya sistemi erişimi bu modül üzerinden yapılır. Her yol, izin verilen
kök klasöre (NOTES_ROOT) göre çözümlenir; `..` veya sembolik bağlantı ile kök
dışına çıkma girişimleri HTTP 403 ile reddedilir.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import time
from datetime import datetime
from pathlib import Path

from fastapi import HTTPException, status

ALLOWED_EXTENSIONS: frozenset[str] = frozenset({".txt", ".md"})
BACKUP_DIR_NAME = "yedek"
MAX_FILE_SIZE = 5 * 1024 * 1024  # 5 MB
SUMMARY_MARKER = "> **Özet:**"


def get_notes_root() -> Path:
    """İzin verilen kök klasör. NOTES_ROOT ortam değişkeni ile değiştirilebilir."""
    raw = os.getenv("NOTES_ROOT", "~")
    root = Path(raw).expanduser().resolve()
    if not root.is_dir():
        raise RuntimeError(f"NOTES_ROOT bir klasör değil: {root}")
    return root


def resolve_safe_path(base_dir: str | Path, target_path: str | Path) -> Path:
    """`target_path`'i `base_dir` içinde kalacak şekilde güvenle çözümler.

    - `~` genişletilir, göreli yollar `base_dir`'e göre yorumlanır.
    - `resolve()` sembolik bağlantıları ve `..` bileşenlerini çözer; sonuç
      `base_dir` dışına çıkıyorsa HTTP 403 fırlatılır.
    """
    base = Path(base_dir).expanduser().resolve()
    raw = str(target_path).strip()
    if not raw or "\x00" in raw:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Geçersiz yol.")

    candidate = Path(raw).expanduser()
    if not candidate.is_absolute():
        candidate = base / candidate

    try:
        resolved = candidate.resolve()
    except (OSError, RuntimeError) as exc:  # ör. sonsuz symlink döngüsü
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Yol çözümlenemedi: {exc}") from exc

    if not resolved.is_relative_to(base):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Erişim reddedildi: yol izin verilen klasörün dışında.",
        )
    return resolved


def ensure_allowed_extension(path: Path) -> None:
    if path.suffix.lower() not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Yalnızca .txt ve .md dosyalarına izin verilir.",
        )


def resolve_note_for_read(root: Path, target_path: str | Path) -> Path:
    """Okunacak bir not dosyasını doğrular: güvenli yol + uzantı + normal dosya."""
    path = resolve_safe_path(root, target_path)
    ensure_allowed_extension(path)
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Dosya bulunamadı.")
    return path


def resolve_directory(root: Path, dir_path: str | Path) -> Path:
    path = resolve_safe_path(root, dir_path)
    if not path.is_dir():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Klasör bulunamadı.")
    return path


def list_notes(root: Path, dir_path: str | Path) -> dict:
    """Klasördeki .txt ve .md dosyalarını (alt klasörlere inmeden) listeler."""
    directory = resolve_directory(root, dir_path)
    files: list[dict] = []
    try:
        entries = list(directory.iterdir())
    except PermissionError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Klasör okunamıyor (izin yok).") from exc

    for entry in entries:
        if entry.name.startswith("."):
            continue
        if entry.suffix.lower() not in ALLOWED_EXTENSIONS:
            continue
        try:
            resolved = entry.resolve()
            # Kök dışına işaret eden sembolik bağlantıları sessizce atla.
            if not resolved.is_relative_to(root) or not resolved.is_file():
                continue
            stat = resolved.stat()
        except OSError:
            continue
        files.append(
            {
                "name": entry.name,
                "path": str(entry.absolute()),
                "ext": entry.suffix.lower(),
                "size": stat.st_size,
                "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
            }
        )

    files.sort(key=lambda f: f["name"].casefold())
    parent = directory.parent if directory != root else None
    return {
        "dir": str(directory),
        "parent": str(parent) if parent and parent.is_relative_to(root) else None,
        "files": files,
    }


def read_text(path: Path) -> str:
    size = path.stat().st_size
    if size > MAX_FILE_SIZE:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            f"Dosya çok büyük ({size // 1024} KB). Sınır: {MAX_FILE_SIZE // 1024 // 1024} MB.",
        )
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        # Eski Windows kaynaklı Türkçe dosyalar için yedek kodlama.
        return path.read_text(encoding="cp1254", errors="replace")
    except PermissionError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Dosya okunamıyor (izin yok).") from exc


def write_text_atomic(root: Path, target_path: str | Path, content: str) -> Path:
    """İçeriği güvenli yola atomik olarak yazar (geçici dosya + os.replace)."""
    path = resolve_safe_path(root, target_path)
    ensure_allowed_extension(path)
    if path.exists() and not path.is_file():
        raise HTTPException(status.HTTP_409_CONFLICT, "Hedef bir dosya değil.")
    path.parent.mkdir(parents=True, exist_ok=True)

    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=path.suffix)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        if path.exists():
            try:
                shutil.copymode(path, tmp_name)
            except OSError:
                pass  # izinler kopyalanamazsa (ör. Windows) yazmaya devam et
        _replace_with_retry(tmp_name, path)
    except Exception:
        Path(tmp_name).unlink(missing_ok=True)
        raise
    return path


def _replace_with_retry(src: str, dst: Path, attempts: int = 5, delay: float = 0.2) -> None:
    """os.replace çağrısını yapar. Windows'ta hedef dosya başka bir program
    (Word, antivirüs, eşzamanlama istemcisi vb.) tarafından açıksa PermissionError
    oluşabilir; kısa süreli kilitler için birkaç kez yeniden dener, olmazsa
    anlaşılır bir HTTP 423 hatası verir."""
    for attempt in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError as exc:
            if attempt < attempts - 1:
                time.sleep(delay * (attempt + 1))
                continue
            raise HTTPException(
                status.HTTP_423_LOCKED,
                f"'{dst.name}' dosyasına yazılamadı: dosya başka bir program tarafından "
                "kullanılıyor veya yazma izni yok. Dosyayı kapatıp tekrar deneyin.",
            ) from exc
        except OSError as exc:
            raise HTTPException(
                status.HTTP_500_INTERNAL_SERVER_ERROR, f"Dosya kaydedilemedi: {exc.strerror or exc}"
            ) from exc


def backup_file(root: Path, source: Path) -> Path:
    """Dosyayı aynı klasördeki `yedek/` altına kopyalar.

    Hedef yol da `resolve_safe_path` ile doğrulanır. Aynı isimde yedek varsa
    üzerine yazmak yerine zaman damgalı yeni bir ad kullanılır.
    """
    source = resolve_note_for_read(root, source)
    backup_dir = resolve_safe_path(root, source.parent / BACKUP_DIR_NAME)
    if backup_dir.exists() and not backup_dir.is_dir():
        raise HTTPException(status.HTTP_409_CONFLICT, "'yedek' adında bir dosya zaten var.")
    backup_dir.mkdir(exist_ok=True)

    target = resolve_safe_path(root, backup_dir / source.name)
    if target.exists():
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        target = resolve_safe_path(root, backup_dir / f"{source.stem}.{stamp}{source.suffix}")
    ensure_allowed_extension(target)
    shutil.copy2(source, target)
    return target


def has_summary(text: str) -> bool:
    return text.lstrip("﻿ \t\r\n").startswith(SUMMARY_MARKER)


def strip_summary(text: str) -> str:
    """Dosyanın başındaki mevcut `> **Özet:**` alıntı bloğunu kaldırır."""
    if not has_summary(text):
        return text
    lines = text.lstrip("﻿ \t\r\n").splitlines()
    idx = 0
    while idx < len(lines) and lines[idx].lstrip().startswith(">"):
        idx += 1
    while idx < len(lines) and not lines[idx].strip():
        idx += 1
    return "\n".join(lines[idx:]) + ("\n" if text.endswith("\n") else "")


def count_words(text: str) -> int:
    return len(text.split())
