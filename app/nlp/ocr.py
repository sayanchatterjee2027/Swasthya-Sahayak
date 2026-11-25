"""Module 6 - OCR: reads the text out of an uploaded prescription or report.

PDF with a text layer -> read directly (needs `pypdf`).
Photo or scan         -> AI vision model when an API key is set, otherwise Tesseract if it is installed.
"""
import re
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


def read_text(path: Path, content_type: str) -> tuple:
    """Returns (text, method)."""
    if not path.is_file():
        raise OCRError("The uploaded file is missing from storage.")
    if content_type == "application/pdf":
        text = _pdf_text(path)
        if len(text) < 20:
            raise OCRError("This PDF has no readable text (it is probably a scan). Upload it as a photo (JPG or PNG) instead.")
        return text, "pdf-text"
    if llm.provider() == "openai":
        data = path.read_bytes()
        for prompt in VISION_PROMPTS:  # a second, simpler wording is tried if the first one is declined
            try:
                text = llm.vision_text(data, content_type, prompt)
            except llm.AIUnavailable as e:
                raise OCRError(str(e))
            if not _is_refusal(text):
                return text, "ai-vision"
        raise OCRError(
            "The AI service declined to read this image. Try a clearer, straighter photo, "
            "or set OPENAI_MODEL in the .env file to a stronger model such as gpt-4o."
        )
    return _tesseract(path), "tesseract"
