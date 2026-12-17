"""Ollama ile iletişim: Markdown dönüştürme ve Map-Reduce özetleme."""

from __future__ import annotations

import os
import re

import httpx

OLLAMA_BASE_URL = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/")
OLLAMA_GENERATE_URL = f"{OLLAMA_BASE_URL}/api/generate"
OLLAMA_TAGS_URL = f"{OLLAMA_BASE_URL}/api/tags"
DEFAULT_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5-coder:latest")
REQUEST_TIMEOUT = float(os.getenv("OLLAMA_TIMEOUT", "120.0"))
CONTEXT_WINDOW = int(os.getenv("OLLAMA_NUM_CTX", "8192"))

SUMMARY_CHUNK_WORDS = 1500
# Dönüştürmede çıktı, girdi kadar uzun olduğundan parçalar daha küçük tutulur.
CONVERT_CHUNK_WORDS = 700

MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9._:/-]{1,100}$")

# ---------------------------------------------------------------------------
# Promptlar (Türkçe notlar için optimize edilmiştir)
# ---------------------------------------------------------------------------

CONVERT_PROMPT = """Sen Türkçe notları düzenleyen titiz bir editörsün. Aşağıdaki düz metin notu temiz ve okunaklı Markdown biçimine dönüştür.

Kurallar:
- Metnin anlamını, bilgisini ve dilini KESİNLİKLE değiştirme. İçerik ekleme, çıkarma, özetleme veya yorum yapma.
- Uygun yerlerde başlıklar (#, ##, ###), madde işaretli (-) veya numaralı (1.) listeler kullan.
- Önemli terimleri **kalın**, gerekli vurguları *italik* yap; abartma.
- Kod, komut veya dosya yolu varsa ``` kod bloğu ya da `satır içi kod` kullan.
- Türkçe karakterleri (ç, ğ, ı, İ, ö, ş, ü) ve yazımı olduğu gibi koru; çeviri yapma.
- Yalnızca Markdown çıktısını ver. Açıklama, giriş cümlesi veya ```markdown çiti ekleme.
{chunk_note}
NOT METNİ:
<<<
{text}
>>>"""

CONVERT_CHUNK_NOTE = """- Bu metin, daha uzun bir notun {index}/{total}. bölümüdür. {heading_rule}
"""
CONVERT_FIRST_CHUNK_RULE = "Uygunsa belgeye bir ana başlık (#) ekleyebilirsin."
CONVERT_OTHER_CHUNK_RULE = "Ana başlık (#) EKLEME; gerekirse yalnızca ## veya ### kullan."

SUMMARY_SINGLE_PROMPT = """Aşağıdaki Türkçe notu oku ve en önemli bilgileri içeren 3-4 maddelik kısa bir Türkçe özet çıkar.

Kurallar:
- Her madde tek bir cümle olsun ve "- " ile başlasın.
- Yalnızca metindeki bilgileri kullan; yorum veya yeni bilgi ekleme.
- Başlık, giriş veya kapanış cümlesi yazma; sadece maddeleri ver.

NOT:
<<<
{text}
>>>"""

SUMMARY_MAP_PROMPT = """Aşağıdaki metin, uzun bir Türkçe notun {index}/{total}. bölümüdür. Bu bölümdeki ana fikirleri, önemli bilgileri, sayıları ve kararları 3-5 maddede Türkçe olarak özetle.

Kurallar:
- Her madde "- " ile başlasın ve kısa olsun.
- Yalnızca bu bölümdeki bilgileri kullan; yorum ekleme.
- Sadece maddeleri yaz.

BÖLÜM:
<<<
{text}
>>>"""

SUMMARY_REDUCE_PROMPT = """Aşağıda, uzun bir Türkçe notun bölümlerinden çıkarılmış ara özetler var. Bunları birleştirerek notun tamamını temsil eden 3-5 maddelik tek bir nihai Türkçe özet yaz.

Kurallar:
- Tekrarlanan bilgileri birleştir, en önemli noktaları öne çıkar.
- Her madde tek bir cümle olsun ve "- " ile başlasın.
- Yeni bilgi ekleme; başlık veya açıklama yazma, sadece maddeleri ver.

ARA ÖZETLER:
<<<
{text}
>>>"""


# ---------------------------------------------------------------------------
# Hatalar
# ---------------------------------------------------------------------------


class OllamaError(Exception):
    """Ollama ile ilgili genel hata."""


class OllamaUnavailableError(OllamaError):
    """Ollama servisine ulaşılamıyor."""


class OllamaTimeoutError(OllamaError):
    """Model zaman aşımına uğradı."""


class OllamaModelNotFoundError(OllamaError):
    """İstenen model yüklü değil."""


# ---------------------------------------------------------------------------
# Yardımcı fonksiyonlar
# ---------------------------------------------------------------------------


def split_into_chunks(text: str, max_words: int = SUMMARY_CHUNK_WORDS) -> list[str]:
    """Metni paragraf bütünlüğünü koruyarak ~max_words kelimelik parçalara böler.

    Paragraflar `\\n\\n` (boş satır) üzerinden ayrılır ve parçaya sığdığı sürece
    birleştirilir. Tek başına `max_words`'ü aşan paragraflar önce satırlara,
    o da yetmezse kelime sayısına göre dilimlenir.
    """
    if max_words < 1:
        raise ValueError("max_words en az 1 olmalı")

    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]
    chunks: list[str] = []
    current: list[str] = []
    current_words = 0

    def flush() -> None:
        nonlocal current, current_words
        if current:
            chunks.append("\n\n".join(current))
        current, current_words = [], 0

    def slice_long_paragraph(paragraph: str) -> list[str]:
        pieces: list[str] = []
        buf: list[str] = []
        buf_words = 0
        for line in paragraph.splitlines():
            words = line.split()
            if not words:
                continue
            if len(words) > max_words:
                if buf:
                    pieces.append("\n".join(buf))
                    buf, buf_words = [], 0
                for i in range(0, len(words), max_words):
                    pieces.append(" ".join(words[i : i + max_words]))
                continue
            if buf_words + len(words) > max_words and buf:
                pieces.append("\n".join(buf))
                buf, buf_words = [], 0
            buf.append(line.strip())
            buf_words += len(words)
        if buf:
            pieces.append("\n".join(buf))
        return pieces

    for paragraph in paragraphs:
        words = len(paragraph.split())
        if words > max_words:
            flush()
            chunks.extend(slice_long_paragraph(paragraph))
            continue
        if current_words + words > max_words:
            flush()
        current.append(paragraph)
        current_words += words

    flush()
    return chunks


_FENCE_RE = re.compile(r"^\s*```(?:markdown|md)?\s*\n(.*?)\n```\s*$", re.DOTALL | re.IGNORECASE)
_BULLET_PREFIX_RE = re.compile(r"^\s*(?:[-*•–]|\d+[.)])\s+")


def clean_markdown_output(output: str) -> str:
    """Modelin bazen eklediği ```markdown çitini temizler."""
    output = output.strip()
    match = _FENCE_RE.match(output)
    if match:
        output = match.group(1).strip()
    return output


def parse_bullets(output: str, max_items: int = 5) -> list[str]:
    """Model çıktısındaki maddeleri ayıklar."""
    bullets: list[str] = []
    for raw in output.splitlines():
        line = raw.strip()
        if not line:
            continue
        lowered = line.casefold().rstrip(":")
        if lowered in {"özet", "**özet**", "nihai özet", "ara özetler"} or line.startswith("#"):
            continue
        line = _BULLET_PREFIX_RE.sub("", line).strip()
        if line:
            bullets.append(line)
    if not bullets and output.strip():
        bullets = [" ".join(output.split())]
    return bullets[:max_items]


def format_summary_block(bullets: list[str]) -> str:
    lines = ["> **Özet:**"]
    lines.extend(f"> - {b}" for b in bullets)
    return "\n".join(lines)


def validate_model_name(model: str | None) -> str:
    name = (model or DEFAULT_MODEL).strip()
    if not MODEL_NAME_RE.match(name):
        raise ValueError("Geçersiz model adı.")
    return name


# ---------------------------------------------------------------------------
# Servis
# ---------------------------------------------------------------------------


class AIService:
    def __init__(self) -> None:
        # CPU üzerinde çalışan yerel modeller yavaş olabileceği için uzun zaman aşımı.
        self.client = httpx.AsyncClient(timeout=REQUEST_TIMEOUT)

    async def close(self) -> None:
        await self.client.aclose()

    async def health(self, model: str | None = None) -> dict:
        model_name = (model or DEFAULT_MODEL).strip()
        try:
            resp = await self.client.get(OLLAMA_TAGS_URL, timeout=3.0)
            resp.raise_for_status()
        except (httpx.HTTPError, OSError) as exc:
            return {
                "ollama": False,
                "model": model_name,
                "model_available": False,
                "models": [],
                "message": f"Ollama servisine ulaşılamıyor ({OLLAMA_BASE_URL}): {type(exc).__name__}",
            }
        models = [m.get("name", "") for m in resp.json().get("models", [])]
        available = any(
            m == model_name or (":" not in model_name and m == f"{model_name}:latest") for m in models
        )
        return {
            "ollama": True,
            "model": model_name,
            "model_available": available,
            "models": models,
            "message": "Hazır"
            if available
            else f"'{model_name}' modeli yüklü değil. Kurmak için: ollama pull {model_name}",
        }

    async def generate(self, prompt: str, model: str | None = None, temperature: float = 0.2) -> str:
        payload = {
            "model": validate_model_name(model),
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": temperature, "num_ctx": CONTEXT_WINDOW},
        }
        try:
            resp = await self.client.post(OLLAMA_GENERATE_URL, json=payload)
        except httpx.ConnectError as exc:
            raise OllamaUnavailableError(
                f"Ollama servisine ulaşılamıyor ({OLLAMA_BASE_URL}). `systemctl start ollama` veya `ollama serve` ile başlatın."
            ) from exc
        except httpx.TimeoutException as exc:
            raise OllamaTimeoutError(
                f"Model {REQUEST_TIMEOUT:.0f} saniye içinde yanıt vermedi. Daha küçük bir model deneyin veya OLLAMA_TIMEOUT değerini artırın."
            ) from exc
        except httpx.HTTPError as exc:
            raise OllamaError(f"Ollama isteği başarısız: {exc}") from exc

        if resp.status_code == 404:
            raise OllamaModelNotFoundError(
                f"Model bulunamadı: {payload['model']}. Kurmak için: ollama pull {payload['model']}"
            )
        if resp.status_code >= 400:
            try:
                detail = resp.json().get("error", resp.text)
            except ValueError:
                detail = resp.text
            raise OllamaError(f"Ollama hatası ({resp.status_code}): {detail}")

        text = resp.json().get("response", "").strip()
        if not text:
            raise OllamaError("Model boş yanıt döndürdü.")
        return text

    async def convert_to_markdown(self, text: str, model: str | None = None) -> str:
        chunks = split_into_chunks(text, CONVERT_CHUNK_WORDS)
        if not chunks:
            raise ValueError("Dönüştürülecek metin boş.")
        total = len(chunks)
        parts: list[str] = []
        for index, chunk in enumerate(chunks, start=1):
            chunk_note = ""
            if total > 1:
                rule = CONVERT_FIRST_CHUNK_RULE if index == 1 else CONVERT_OTHER_CHUNK_RULE
                chunk_note = CONVERT_CHUNK_NOTE.format(index=index, total=total, heading_rule=rule)
            prompt = CONVERT_PROMPT.format(text=chunk, chunk_note=chunk_note)
            output = await self.generate(prompt, model, temperature=0.1)
            parts.append(clean_markdown_output(output))
        return "\n\n".join(parts).strip() + "\n"

    async def summarize(self, text: str, model: str | None = None) -> tuple[list[str], int]:
        """Map-Reduce özetleme. (maddeler, parça sayısı) döndürür."""
        chunks = split_into_chunks(text, SUMMARY_CHUNK_WORDS)
        if not chunks:
            raise ValueError("Özetlenecek metin boş.")

        if len(chunks) == 1:
            output = await self.generate(SUMMARY_SINGLE_PROMPT.format(text=chunks[0]), model, 0.3)
            return parse_bullets(output, max_items=4), 1

        # Map: her parçayı ayrı özetle (yerel model tek seferde bir istek işler,
        # bu yüzden sıralı çalıştırmak CPU'yu boğmaz).
        partials: list[str] = []
        total = len(chunks)
        for index, chunk in enumerate(chunks, start=1):
            output = await self.generate(
                SUMMARY_MAP_PROMPT.format(index=index, total=total, text=chunk), model, 0.3
            )
            bullets = parse_bullets(output, max_items=5)
            partials.append(f"Bölüm {index}:\n" + "\n".join(f"- {b}" for b in bullets))

        # Reduce: ara özetleri tek bir nihai özette birleştir.
        output = await self.generate(SUMMARY_REDUCE_PROMPT.format(text="\n\n".join(partials)), model, 0.3)
        return parse_bullets(output, max_items=5), total
