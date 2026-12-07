"""OCR helpers for uploaded medical documents.

PDF text is extracted with pypdf. Images use AI vision or local Tesseract.
The caller provides a temporary file materialized from the database BLOB.
"""
import re
from io import BytesIO
from pathlib import Path

from . import llm


class OCRError(Exception):
    """The document could not be read. The message is safe to show to the user."""


VISION_PROMPTS = [
    "Transcribe all the text in this medical document exactly as written, line by line. "
    "Do not correct, interpret or summarise anything, and do not change medicine names or numbers. "
    "If a word cannot be read, write [unclear]. Return only the text.",
    "Please read the printed and handwritten text in this picture and write it out as plain text, one line at a time. "
    "If a word is hard to read, write [unclear] instead of guessing.",
]
_REFUSAL = re.compile(r"^(?:i['\u2019]m sorry|sorry|i can['\u2019]t|i cannot|i am unable|i['\u2019]m unable|unable to)", re.I)


def _is_refusal(text: str) -> bool:
    t = (text or "").strip()
    return not t or (len(t) < 200 and bool(_REFUSAL.match(t)))


def _pdf_text(path: Path) -> str:
    try:
        from pypdf import PdfReader
    except ImportError:
        raise OCRError("PDF reading needs the 'pypdf' package. Run: pip install pypdf")
    try:
        reader = PdfReader(str(path))
        return "\n".join((page.extract_text() or "") for page in reader.pages[:10]).strip()
    except Exception:
        raise OCRError("This PDF could not be opened.")


def _tesseract(path: Path) -> str:
    try:
        import pytesseract
        from PIL import Image
        return pytesseract.image_to_string(Image.open(path)).strip()
    except Exception:
        raise OCRError(
            "No reader is available for photos. Set OPENAI_API_KEY in the .env file, "
            "or install Tesseract OCR with: pip install pytesseract pillow"
        )


def _vision_image(path: Path, content_type: str) -> tuple:
    """Read the original image bytes without conversion, as in the Milestone 2 OCR flow."""
    return path.read_bytes(), content_type

def _pdf_scan_text(path: Path) -> tuple:
    """Render scanned PDF pages and OCR each page, preserving page order."""
    try:
        import fitz
    except ImportError:
        raise OCRError("Scanned PDF recognition needs PyMuPDF. Install it with: pip install pymupdf")
    try:
        document = fitz.open(str(path))
        pages = []
        for page in document[:10]:
            png = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False).tobytes("png")
            if llm.provider() == "openai":
                page_text = llm.vision_text(png, "image/png", VISION_PROMPTS[0])
            else:
                try:
                    import pytesseract
                    from PIL import Image
                    page_text = pytesseract.image_to_string(Image.open(BytesIO(png))).strip()
                except Exception:
                    raise OCRError("Scanned PDF recognition needs an AI key or Tesseract OCR installed.")
            pages.append(page_text)
        document.close()
        result = "\\n\\n".join(pages).strip()
        if len(result) < 10:
            raise OCRError("No readable text was found in this scanned PDF. Try a clearer scan.")
        return result, "ai-vision-pdf" if llm.provider() == "openai" else "tesseract-pdf"
    except OCRError:
        raise
    except Exception:
        raise OCRError("This scanned PDF could not be rendered. Try uploading a clear PDF or image.")


def read_text(path: Path, content_type: str) -> tuple:
    """Returns (text, method)."""
    if not path.is_file():
        raise OCRError("The uploaded file is missing from storage.")
    if content_type == "application/pdf":
        text = _pdf_text(path)
        if len(text) < 20:
            return _pdf_scan_text(path)
        return text, "pdf-text"
    if content_type not in {"image/jpeg", "image/png", "image/webp"}:
        raise OCRError("Unsupported image format. Please upload a PDF, JPG, PNG or WebP file.")
    if content_type == "image/webp":
        # Decode once up front so unsupported/corrupt WebP files fail with a useful OCR error.
        data, mime = _vision_image(path, content_type)
    else:
        data, mime = path.read_bytes(), content_type
    if llm.provider() == "openai":
        for prompt in VISION_PROMPTS:
            try:
                text = llm.vision_text(data, mime, prompt)
            except llm.AIUnavailable as e:
                raise OCRError(str(e))
            if not _is_refusal(text):
                return text, "ai-vision"
        raise OCRError(
            "The AI service declined to read this image. Try a clearer, straighter photo, "
            "or set OPENAI_MODEL in the .env file to a stronger model such as gpt-4o."
        )
    return _tesseract(path), "tesseract"
