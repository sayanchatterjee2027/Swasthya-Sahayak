"""Milestone 2 endpoints: OCR, NLP extraction, simplification, translation, symptom guide, knowledge base."""
import hashlib
import json
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..ai_models import AiExplanation
from ..config import settings
from ..constants import SUPPORTED_LANGUAGES, Role
from ..database import get_db
from ..deps import get_accessible_patient, get_current_user, get_record_for_user, require_roles
from ..models import DischargeSummary, Document, HealthContent, MedicalReport, Prescription, User
from ..nlp import llm, nlp_engine, ocr, simplifier, translator
from ..nlp.seed_data import SEED

router = APIRouter(prefix="/ai", tags=["AI: OCR, NLP, Translation, Symptom Guide"])

KINDS = {"prescriptions": Prescription, "discharge-summaries": DischargeSummary, "medical-reports": MedicalReport}


class TextIn(BaseModel):
    text: str = Field(min_length=1, max_length=20000)


class TranslateIn(TextIn):
    target_language: str


def _lang(code: Optional[str], fallback: str = "en") -> str:
    code = (code or fallback or "en").lower()
    if code not in SUPPORTED_LANGUAGES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Unsupported language '{code}'")
    return code


def _ai_call(fn, *args):
    try:
        return fn(*args)
    except (llm.AIUnavailable, ocr.OCRError) as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e))


@router.get("/status")
def ai_status(_: User = Depends(get_current_user)):
    """Which engine is active: the AI service or the offline demo mode."""
    p = llm.provider()
    return {
        "provider": p,
        "model": settings.OPENAI_MODEL if p == "openai" else None,
        "offline_translation_languages": list(translator.DEMO_LANGS),
    }


# ---------- Module 6 + 3: OCR and NLP extraction ----------
def _form_fields(entities: dict) -> dict:
    """The prescription form fields, filled from the extracted data (for the user to check)."""
    lines = []
    for m in entities.get("medicines") or []:
        freq = simplifier.FREQ_EN.get(m.get("frequency_key"), m.get("frequency_text") or "")
        timing = simplifier.TIMING_EN.get(m.get("timing_key"), "")
        lines.append(" | ".join([m["name"], m.get("dose") or "", freq, str(m.get("duration_days") or ""), timing]).rstrip(" |"))
    dx = entities.get("diagnosis") or ", ".join(simplifier.DISEASE_EN.get(k, k) for k in entities.get("diseases") or [])
    return {
        "diagnosis": dx or "", "doctor_name": entities.get("doctor_name") or "",
        "prescribed_date": entities.get("prescribed_date") or "", "items": "\n".join(lines),
    }


@router.post("/extract")
def extract_from_text(payload: TextIn, _: User = Depends(get_current_user)):
    """Find diseases, medicines and treatment instructions in pasted text."""
    entities, used = _ai_call(nlp_engine.extract, payload.text)
    return {"provider": used, "entities": entities, "form": _form_fields(entities)}


@router.post("/documents/{document_id}/read")
def read_document(document_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """OCR an uploaded prescription or report, then extract the medicines from the text."""
    doc = get_record_for_user(db, Document, document_id, user)
    path = Path(settings.UPLOAD_DIR) / str(doc.patient_id) / doc.stored_filename
    text, method = _ai_call(ocr.read_text, path, doc.content_type)
    entities, used = _ai_call(nlp_engine.extract, text)
    return {"method": method, "provider": used, "text": text, "entities": entities, "form": _form_fields(entities)}


# ---------- Modules 1, 2, 3: explain a record in the patient's language ----------
def _rx_entities(rx: Prescription) -> dict:
    meds = []
    for i in rx.items:
        meds.append({
            "name": i.medicine_name, "dose": i.dosage,
            "frequency_key": nlp_engine.parse_frequency(i.frequency or ""),
            "frequency_text": i.frequency,
            "timing_key": nlp_engine.parse_timing(f"{i.timing or ''} {i.instructions or ''} {i.frequency or ''}"),
            "duration_days": i.duration_days,
        })
    return {
        "diagnosis": rx.diagnosis, "diseases": nlp_engine.find_diseases(rx.diagnosis or ""),
        "medicines": meds, "instructions": nlp_engine.extract_instructions(rx.notes or ""),
        "details": [rx.notes] if rx.notes else [],
    }


def _build_simple(kind: str, rec) -> tuple:
    """Returns (source_for_hash, simple_english_explanation)."""
    if kind == "prescriptions":
        ent = _rx_entities(rec)
        source = ent
        simple = simplifier.simplify(ent, "Prescription")
    elif kind == "discharge-summaries":
        source = "\n".join(x for x in (
            f"Diagnosis: {rec.diagnosis}" if rec.diagnosis else "", rec.treatment_summary or "",
            rec.medications_on_discharge or "", rec.follow_up_instructions or "") if x)
        ent, _ = _ai_call(nlp_engine.extract, source)
        ent["details"] = [x for x in (rec.treatment_summary, rec.follow_up_instructions) if x]
        simple = simplifier.simplify(ent, "Discharge summary")
        if rec.follow_up_date:
            simple["follow_up_date"] = str(rec.follow_up_date)
            simple["follow_up"] = f"Follow-up date: {rec.follow_up_date}"
        source = [source, str(rec.follow_up_date)]
    else:
        source = "\n".join(x for x in (rec.title, rec.findings or "", rec.summary or "") if x)
        ent, _ = _ai_call(nlp_engine.extract, source)
        ent["medicines"], ent["instructions"] = [], []
        ent["details"] = [x for x in (rec.summary, rec.findings) if x]
        simple = simplifier.simplify(ent, f"{rec.report_type}: {rec.title}")
        source = [source]
    return source, simple


def _explain(db: Session, user: User, kind: str, record_id: int, language: Optional[str], refresh: bool) -> dict:
    rec = get_record_for_user(db, KINDS[kind], record_id, user)
    patient = db.get(User, rec.patient_id)
    lang = _lang(language, patient.preferred_language)
    source, simple = _build_simple(kind, rec)
    digest = hashlib.sha256((json.dumps(source, sort_keys=True, default=str) + llm.provider()).encode()).hexdigest()

    row = db.query(AiExplanation).filter_by(record_type=kind, record_id=record_id, language=lang).first()
    if row and row.source_hash == digest and not refresh:
        return {**json.loads(row.content), "cached": True}

    result, used = _ai_call(translator.explain, simple, lang)
    result.update({"provider": used, "record_type": kind, "record_id": record_id, "source_language": getattr(rec, "original_language", "en")})
    if used == "demo" and result["source_language"] != "en":
        result["notice"] = (result.get("notice", "") + " Offline demo mode reads English text only.").strip()
    payload = json.dumps(result, ensure_ascii=False)
    if row:
        row.source_hash, row.content, row.provider = digest, payload, used
    else:
        db.add(AiExplanation(patient_id=rec.patient_id, record_type=kind, record_id=record_id,
                             language=lang, provider=used, source_hash=digest, content=payload))
    db.commit()
    return {**result, "cached": False}


@router.post("/{kind}/{record_id}/explain")
def explain_record(
    kind: str,
    record_id: int,
    language: Optional[str] = Query(None, description="Language code; defaults to the patient's preferred language"),
    refresh: bool = False,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Explain a prescription, discharge summary or medical report in simple words, in the patient's language.
    kind is one of: prescriptions, discharge-summaries, medical-reports"""
    if kind not in KINDS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown record type")
    return _explain(db, user, kind, record_id, language, refresh)


@router.post("/translate")
def translate_free_text(payload: TranslateIn, _: User = Depends(get_current_user)):
    """Translate any text into one of the supported languages. Needs the AI key."""
    lang = _lang(payload.target_language)
    return {"language": lang, "translation": _ai_call(translator.translate_text, payload.text, lang)}


# ---------- Modules 4 and 5: symptom guide and multilingual knowledge base ----------
def _key_of(tags: Optional[str]) -> str:
    for t in (tags or "").split(","):
        if t.startswith("key:"):
            return t[4:]
    return ""


@router.post("/knowledge/seed", status_code=status.HTTP_201_CREATED)
def seed_knowledge(db: Session = Depends(get_db), admin: User = Depends(require_roles(Role.admin))):
    """Load the starter symptom guide and awareness content (English, Hindi, Bengali). Safe to run again."""
    added = 0
    for item in SEED:
        for lang in ("en", "hi", "bn"):
            title, body = item[lang]
            if db.query(HealthContent).filter_by(title=title, language=lang).first():
                continue
            tags = ",".join([item["kind"], f"key:{item['key']}", item["tags"]])
            db.add(HealthContent(created_by_id=admin.id, title=title, body=body, category=item["category"],
                                 language=lang, tags=tags, is_published=True))
            added += 1
    db.commit()
    return {"added": added}


@router.get("/symptoms")
def symptom_guide(
    q: Optional[str] = None,
    language: Optional[str] = None,
    topics: str = Query("symptom", description="symptom = symptom guide, info = prevention and awareness, all = both"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Search the symptom guide and awareness content in the user's language (English if not available)."""
    lang = _lang(language, user.preferred_language)
    english = db.query(HealthContent).filter(HealthContent.language == "en", HealthContent.is_published.is_(True))
    if topics == "symptom":
        english = english.filter(HealthContent.tags.ilike("symptom%"))
    elif topics == "info":
        english = english.filter(HealthContent.tags.ilike("info%"))
    if q:
        like = f"%{q}%"
        english = english.filter(HealthContent.title.ilike(like) | HealthContent.body.ilike(like) | HealthContent.tags.ilike(like))

    items = []
    rows = english.order_by(HealthContent.title).all()
    if q:  # topics whose title or tags match come first
        rows.sort(key=lambda r: q.lower() not in f"{r.title} {r.tags or ''}".lower())
    for en in rows:
        item = {"id": en.id, "title": en.title, "body": en.body, "category": en.category, "language": "en", "translated": False}
        if lang != "en":
            local = db.query(HealthContent).filter(
                HealthContent.language == lang, HealthContent.tags.ilike(f"%key:{_key_of(en.tags)}%"),
                HealthContent.is_published.is_(True)).first()
            if local:
                item.update(id=local.id, title=local.title, body=local.body, language=lang)
            elif llm.provider() == "openai":
                try:
                    item.update(title=translator.translate_text(en.title, lang), body=translator.translate_text(en.body, lang),
                                language=lang, translated=True)
                except llm.AIUnavailable:
                    item["notice"] = "Not available in your language yet. Showing English."
            else:
                item["notice"] = "Not available in your language yet. Showing English."
        items.append(item)
    return {"language": lang, "count": len(items), "items": items}
