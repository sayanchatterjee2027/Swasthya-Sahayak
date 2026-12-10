"""Milestone 2 endpoints: OCR, NLP extraction, simplification, translation, symptom guide, knowledge base."""
import hashlib
import json
import tempfile
import base64
from datetime import datetime, timedelta, timezone

import httpx
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..ai_models import AiExplanation
from ..config import settings
from ..constants import ALLOWED_UPLOADS, SUPPORTED_LANGUAGES, DocumentType, Role
from ..database import get_db
from ..deps import get_accessible_patient, get_current_user, get_record_for_user, require_roles, resolve_patient_id, user_has_permission
from ..models import (DischargeSummary, Document, HealthContent, MedicalReport, Prescription, User,
                      PatientProfile, MedicationReminder, MedicationReminderLog)
from ..nlp import llm, nlp_engine, ocr, simplifier, translator
from ..nlp.seed_data import SEED
from .documents import _signature_ok, MAX_BYTES

router = APIRouter(prefix="/ai", tags=["AI: OCR, NLP, Translation, Symptom Guide"])

KINDS = {"prescriptions": Prescription, "discharge-summaries": DischargeSummary, "medical-reports": MedicalReport}


class TextIn(BaseModel):
    text: str = Field(min_length=1, max_length=20000)


class TranslateIn(TextIn):
    target_language: str


class UiTranslateIn(BaseModel):
    strings: List[str] = Field(min_length=1, max_length=80)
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
    """Map every recognised prescription field into the editable record form.

    The complete OCR transcription is saved in Prescription.notes so information
    that has no dedicated database column is not silently discarded.
    """
    lines = []
    for m in entities.get("medicines") or []:
        freq = simplifier.FREQ_EN.get(m.get("frequency_key"), m.get("frequency_text") or "")
        timing = simplifier.TIMING_EN.get(m.get("timing_key"), "")
        duration = str(m.get("duration_days") or "")
        dose = m.get("dose") or ""
        lines.append(" | ".join([m["name"], dose, freq, duration, timing]).rstrip(" |"))
    dx = entities.get("diagnosis") or ", ".join(simplifier.DISEASE_EN.get(k, k) for k in entities.get("diseases") or [])
    return {
        "diagnosis": dx or "", "doctor_name": entities.get("doctor_name") or "",
        "hospital_name": entities.get("hospital_name") or "",
        "prescribed_date": entities.get("prescribed_date") or "",
        "items": "\n".join(lines), "notes": entities.get("raw_text") or "",
        "medicine_lines": entities.get("medicine_lines") or [],
        "patient_name": entities.get("patient_name") or "",
        "patient_age": entities.get("patient_age"),
        "patient_gender": entities.get("patient_gender") or "",
        "tests": entities.get("tests") or [], "test_results": entities.get("test_results") or [],
        "vitals": entities.get("vitals") or [], "allergies": entities.get("allergies") or [],
        "advice": entities.get("advice") or [], "precautions": entities.get("precautions") or [],
        "follow_up_details": entities.get("follow_up_details") or [],
        "referrals": entities.get("referrals") or [],
        "other_details": entities.get("other_details") or [],
    }

@router.post("/extract")
def extract_from_text(payload: TextIn, _: User = Depends(get_current_user)):
    """Find diseases, medicines and treatment instructions in pasted text."""
    entities, used = _ai_call(nlp_engine.extract, payload.text)
    return {"provider": used, "entities": entities, "form": _form_fields(entities)}


def _recognize_document(data: bytes, suffix: str, content_type: str) -> dict:
    with tempfile.TemporaryDirectory() as temp_dir:
        temp_path = Path(temp_dir) / f"document{suffix}"
        temp_path.write_bytes(data)
        text, method = _ai_call(ocr.read_text, temp_path, content_type)
    if not text.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "No readable text found. Try a clearer file.")
    entities, used = _ai_call(nlp_engine.extract, text)
    return {"method": method, "provider": used, "text": text, "entities": entities, "form": _form_fields(entities)}


@router.post("/documents/preview")
def preview_document(
    file: UploadFile = File(...),
    patient_id: Optional[int] = Form(None),
    document_type: DocumentType = Form(DocumentType.other),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Read a temporary upload without creating a medical document or record."""
    pid = resolve_patient_id(user, patient_id)
    get_accessible_patient(db, user, pid)
    if user.role == Role.healthcare_worker.value and not user_has_permission(db, user, "upload_patient_documents"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Your account is not allowed to upload patient documents")
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED_UPLOADS or file.content_type not in ALLOWED_UPLOADS[suffix]:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Choose a supported PDF or image")
    data = file.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "File too large")
    if not data or not _signature_ok(suffix, data[:16]):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "File content does not match its type")
    return _recognize_document(data, suffix, file.content_type)


@router.post("/documents/{document_id}/read")
def read_document(document_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """OCR a saved document, within the same patient access rules as viewing it."""
    doc = get_record_for_user(db, Document, document_id, user)
    if doc.file_data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File content is unavailable; please upload this document again")
    suffix = Path(doc.original_filename).suffix or ".bin"
    return _recognize_document(doc.file_data, suffix, doc.content_type)


# ---------- Modules 1, 2, 3: explain a record in the patient's language ----------
def _rx_entities(rx: Prescription, document_text: Optional[str] = None) -> dict:
    meds = []
    for i in rx.items:
        meds.append({
            "name": i.medicine_name, "dose": i.dosage,
            "frequency_key": nlp_engine.parse_frequency(i.frequency or ""),
            "frequency_text": i.frequency,
            "timing_key": nlp_engine.parse_timing(f"{i.timing or ''} {i.instructions or ''} {i.frequency or ''}"),
            "duration_days": i.duration_days,
        })
    full_text = "\n".join(x for x in (document_text, rx.notes) if x)
    # Keep the original prescription wording available so tests, advice, precautions,
    # review instructions and other legible notes are not reduced to medicine fields.
    metadata = nlp_engine.rule_entities(full_text)
    sections = nlp_engine._split_other_sections(full_text, meds)
    return {
        "diagnosis": rx.diagnosis or metadata.get("diagnosis"),
        "diseases": nlp_engine.find_diseases(rx.diagnosis or metadata.get("diagnosis") or ""),
        "doctor_name": rx.doctor_name or metadata.get("doctor_name"),
        "doctor_qualification": metadata.get("doctor_qualification"),
        "hospital_name": rx.hospital_name or metadata.get("hospital_name"),
        "patient_name": metadata.get("patient_name"), "patient_age": metadata.get("patient_age"),
        "patient_gender": metadata.get("patient_gender"),
        "prescribed_date": rx.prescribed_date or metadata.get("prescribed_date"),
        "medicines": meds, "instructions": nlp_engine.extract_instructions(full_text),
        **sections, "details": [],
    }


def _build_simple(kind: str, rec, document_text: Optional[str] = None) -> tuple:
    """Returns (source_for_hash, simple_english_explanation)."""
    if kind == "prescriptions":
        ent = _rx_entities(rec, document_text)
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
    document_text = None
    if kind == "prescriptions" and rec.document_id:
        doc = db.get(Document, rec.document_id)
        if doc and doc.file_data:
            suffix = Path(doc.original_filename).suffix or ".bin"
            try:
                with tempfile.TemporaryDirectory() as temp_dir:
                    temp_path = Path(temp_dir) / f"prescription{suffix}"
                    temp_path.write_bytes(doc.file_data)
                    document_text, _ = _ai_call(ocr.read_text, temp_path, doc.content_type)
            except (ocr.OCRError, HTTPException):
                # The saved prescription fields and notes remain available if the original
                # attachment can no longer be decoded or its OCR provider is unavailable.
                document_text = None
    source, simple = _build_simple(kind, rec, document_text)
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


@router.post("/translate-ui")
def translate_ui(payload: UiTranslateIn, _: User = Depends(get_current_user)):
    """Translate batches of interface labels while preserving placeholders and numeric values."""
    lang = _lang(payload.target_language)
    if lang == "en":
        return {"language": lang, "translations": payload.strings}
    if llm.provider() != "openai":
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Interface translation needs the AI service. Showing English.")
    source = payload.strings
    system = (
        f"Translate each user-interface phrase into {SUPPORTED_LANGUAGES[lang]}. Use natural, concise wording "
        "appropriate for a healthcare app used by patients and health workers. Return JSON with one key "
        "'translations' containing exactly the same number of strings in the same order. Preserve numbers, "
        "dates, names, medicine names, units, punctuation where useful, and placeholders such as {name}, "
        "{{value}}, %s, and HTML entities exactly. Do not explain or add content."
    )
    result = _ai_call(llm.chat_json, system, json.dumps(source, ensure_ascii=False))
    translated = result.get("translations")
    if not isinstance(translated, list) or len(translated) != len(source) or not all(isinstance(x, str) and x.strip() for x in translated):
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "The translation response was incomplete. Showing English.")
    return {"language": lang, "translations": translated}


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


def _is_guide():
    return HealthContent.tags.ilike("symptom%") | HealthContent.tags.ilike("info%")


@router.get("/knowledge/coverage")
def knowledge_coverage(db: Session = Depends(get_db), _: User = Depends(require_roles(Role.admin))):
    """How many of the guides exist in each language, and how many of those are machine-translated."""
    count, machine = {}, {}
    for lang, tags in db.query(HealthContent.language, HealthContent.tags).filter(_is_guide()).all():
        count[lang] = count.get(lang, 0) + 1
        if (tags or "").endswith(",mt"):
            machine[lang] = machine.get(lang, 0) + 1
    return {
        "total": count.get("en", 0),
        "languages": [{"code": c, "name": n, "count": count.get(c, 0), "machine_translated": machine.get(c, 0)}
                      for c, n in SUPPORTED_LANGUAGES.items()],
    }


@router.post("/knowledge/translate")
def translate_guides(
    language: str,
    limit: int = Query(25, ge=1, le=60, description="Most guides to translate in one request"),
    db: Session = Depends(get_db),
    admin: User = Depends(require_roles(Role.admin)),
):
    """Translate the guides that are missing in one language with the AI and save them, marked as machine-translated."""
    lang = _lang(language)
    if lang == "en":
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "English is the source language. Choose another language.")
    if llm.provider() != "openai":
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Translating the guides needs an AI key. Add OPENAI_API_KEY to the .env file.")
    english = db.query(HealthContent).filter(HealthContent.language == "en", _is_guide()).order_by(HealthContent.id).all()
    have = {_key_of(r.tags) for r in db.query(HealthContent).filter(HealthContent.language == lang, _is_guide()).all()}
    todo = [e for e in english if _key_of(e.tags) not in have]
    added, failed = 0, []
    for en in todo[:limit]:
        try:
            title, body = translator.translate_guide(en.title, en.body, lang)
        except llm.AIUnavailable as e:
            failed.append({"key": _key_of(en.tags), "error": str(e)})
            if len(failed) >= 3:  # stop early if the service keeps failing
                break
            continue
        db.add(HealthContent(created_by_id=admin.id, title=title, body=body, category=en.category, language=lang,
                             tags=(en.tags or "") + ",mt", is_published=True))
        db.commit()
        added += 1
    return {"language": lang, "added": added, "failed": failed, "missing": len(todo) - added}


class HealthAssistantIn(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    language: Optional[str] = None


@router.post("/health-assistant")
def health_assistant(
    payload: HealthAssistantIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Answer general health questions safely, prioritizing published health education material."""
    language = _lang(payload.language, user.preferred_language)
    question = payload.question.strip()
    guides = (db.query(HealthContent)
              .filter(HealthContent.is_published.is_(True), HealthContent.language == "en")
              .order_by(HealthContent.title).limit(80).all())

    # Attach personal prescription information only when the signed-in user asks
    # about their own uploaded/saved prescription or medicines.
    rx_terms = (
        # English: include natural voice-query variations, not only the exact
        # phrase "my prescription". Voice recognition often transcribes
        # questions such as "what does the prescription say?".
        "prescription", "prescribed to me", "my prescribed", "medicine prescribed",
        "medicines prescribed", "my medicine", "my medicines", "my medication",
        "my medications", "my dosage", "my dose", "what medicine", "which medicine",
        "what medicines", "which medicines", "what dose", "how should i take",
        "what am i taking", "what medicines am i taking", "my medical record",
        "my medical records", "my health record", "my health records",
        # Common South Asian-language phrases.
        "প্রেসক্রিপশন", "আমার ওষুধ", "আমার প্রেসক্রিপশন", "मेरी दवा",
        "मेरा प्रिस्क्रिप्शन", "माझे औषध", "నా మందులు", "என் மருந்து",
        "ਮੇਰੀ ਦਵਾਈ", "میری دوا", "എന്റെ മരുന്ന്", "ನನ್ನ ಔಷಧಿ",
    )
    normalized_question = " ".join(question.casefold().split())
    wants_personal_rx = any(term in normalized_question for term in rx_terms)
    personal_rx_context = ""
    personal_rx_refs = []
    if wants_personal_rx:
        saved_prescriptions = (
            db.query(Prescription)
            .filter(Prescription.patient_id == user.id)
            .order_by(Prescription.prescribed_date.desc(), Prescription.id.desc())
            .limit(5).all()
        )
        if not saved_prescriptions:
            return {
                "answer": "I couldn't find a saved prescription in your account yet. Please upload your prescription and make sure it has been saved under My Records → Prescriptions. Then ask me again and I can explain the information recorded there.",
                "language": language, "provider": "account_records",
                "references": [], "translated": False,
            }
        explanations = []
        for rx in saved_prescriptions:
            explained = _explain(db, user, "prescriptions", rx.id, language, False)
            personal_rx_refs.append({
                "title": f"Prescription dated {rx.prescribed_date}" + (f" · {rx.doctor_name}" if rx.doctor_name else ""),
                "category": "Your saved prescription", "record_id": rx.id,
            })
            explanations.append({
                "prescribed_date": str(rx.prescribed_date), "doctor_name": rx.doctor_name,
                "hospital_name": rx.hospital_name, "diagnosis": rx.diagnosis,
                "explanation": explained,
            })
        personal_rx_context = json.dumps(explanations, ensure_ascii=False, default=str)

    if wants_personal_rx and llm.provider() != "openai":
        parts = ["I found your saved prescription information."]
        for item in explanations:
            exp = item["explanation"]
            parts.append("Prescription date: " + item["prescribed_date"])
            if item.get("doctor_name"): parts.append("Doctor: " + item["doctor_name"])
            if item.get("hospital_name"): parts.append("Hospital: " + item["hospital_name"])
            if item.get("diagnosis"): parts.append("Diagnosis recorded: " + item["diagnosis"])
            for med in exp.get("medicines", []):
                parts.append("Medicine: " + str(med.get("name") or "Not clear") +
                             (", dose: " + str(med.get("dose")) if med.get("dose") else "") +
                             (". Instructions: " + str(med.get("how_to_take")) if med.get("how_to_take") else ""))
            for key, label in (("overview", "Summary"), ("summary", "Summary"),
                               ("tests", "Tests"), ("test_results", "Test results"),
                               ("vitals", "Recorded vital signs"), ("allergies", "Allergies"),
                               ("advice", "Doctor's advice"), ("precautions", "Precautions"),
                               ("follow_up", "Follow-up"), ("instructions", "Instructions")):
                value = exp.get(key)
                if value:
                    values = value if isinstance(value, list) else [value]
                    parts.extend(label + ": " + str(v.get("text", v) if isinstance(v, dict) else v) for v in values)
        parts.append("I am explaining what is saved in your record, not changing your doctor's instructions. If any handwriting or dose is unclear, confirm it with your doctor or pharmacist.")
        return {"answer": "\\n".join(parts), "language": language,
                "provider": "saved_prescription", "references": personal_rx_refs,
                "translated": language != "en"}

    if llm.provider() != "openai":
        # In demo mode, return a relevant curated guide rather than pretending to provide AI answers.
        terms = [word.lower() for word in question.split() if len(word) > 3]
        ranked = sorted(guides, key=lambda item: sum(
            term in (item.title + " " + item.body + " " + (item.tags or "")).lower()
            for term in terms), reverse=True)
        relevant = [item for item in ranked if any(
            term in (item.title + " " + item.body + " " + (item.tags or "")).lower()
            for term in terms)][:3]
        if not relevant:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                                "General AI health answers are unavailable in demo mode. Configure the AI provider to enable this assistant.")
        answer = "\n\n".join(item.title + ": " + item.body for item in relevant)
        return {"answer": answer, "language": "en", "provider": "curated_guides",
                "references": [{"title": item.title, "category": item.category} for item in relevant],
                "translated": False}
    context = "\n\n".join(
        f"GUIDE: {item.title}\nCATEGORY: {item.category}\nCONTENT: {item.body[:3500]}"
        for item in guides
    )
    system = (
        "You are a cautious rural-community health education assistant. Answer the user's general health "
        "question clearly and empathetically. Prioritize the supplied published health guides as the "
        "trusted project knowledge base; do not claim a guide supports a fact it does not contain. "
        "You may provide widely accepted general health education when the guides do not cover the question, "
        "but do not diagnose, prescribe, recommend medicine doses, or replace a clinician. Explain uncertainty. "
        "For severe symptoms such as difficulty breathing, chest pain, unconsciousness, severe bleeding, "
        "seizures, or signs of stroke, advise urgent local emergency medical care immediately. "
        "For pregnancy, infants, children, and older adults, use extra caution and encourage professional care. "
        "Do not invent emergency phone numbers or nearby facilities. You may use personal prescription details only when explicitly supplied below from the authenticated user's own saved records; never infer or expose another patient's records. If those details are absent, say you cannot see the prescription. "
        "Answer in the requested language when possible. Use very simple everyday words and short sentences. Do not use bullet points, bullet symbols, numbered lists, asterisks, Markdown, or hash headings. Write in short, simple sentences and brief paragraphs. Use plain text only. Use a short plain-language heading only when useful. Keep the answer concise and practical."
    )
    personal_context = ("\\n\\nAuthenticated user's own saved prescription details (use only for this user's questions):\\n" + personal_rx_context) if personal_rx_context else ""
    prompt = f"Requested response language: {SUPPORTED_LANGUAGES[language]} ({language})\\nQuestion: {question}\\n\\nPublished health guide context:\\n{context or 'No published guides are currently available.'}{personal_context}"
    try:
        answer = llm.chat_text(system, prompt)
    except llm.AIUnavailable as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc))
    references = personal_rx_refs if wants_personal_rx else [{"title": item.title, "category": item.category} for item in guides[:12]]
    return {"answer": answer, "language": language, "provider": "openai",
            "references": references, "translated": language != "en"}



@router.get("/recommendations")
def personalized_health_recommendations(
    patient_id: Optional[int] = None,
    language: Optional[str] = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Offer non-diagnostic health education based on the selected patient's own saved profile and dose log."""
    pid = resolve_patient_id(user, patient_id)
    patient = get_accessible_patient(db, user, pid)
    lang = _lang(language, patient.preferred_language)
    profile = db.query(PatientProfile).filter(PatientProfile.user_id == pid).first()
    reminders = db.query(MedicationReminder).filter(
        MedicationReminder.patient_id == pid, MedicationReminder.is_active.is_(True)
    ).all()
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=7)
    logs = db.query(MedicationReminderLog).filter(
        MedicationReminderLog.patient_id == pid,
        MedicationReminderLog.scheduled_for >= since,
        MedicationReminderLog.scheduled_for <= now
    ).all()
    taken = sum(1 for item in logs if item.status == "taken")
    skipped = sum(1 for item in logs if item.status == "skipped")
    missed = sum(1 for item in logs if item.status == "missed")
    recommendations = []

    if skipped or missed:
        recommendations.append({
            "type": "medication_follow_up",
            "title": "Review your recent medicine schedule",
            "description": (f"Your last 7 days show {taken} recorded taken, {skipped} skipped and {missed} missed doses. "
                            "Review the schedule with your healthcare worker if it is difficult to follow. "
                            "Do not double a dose or change instructions on your own."),
            "reason": "Recent medication dose records",
            "content": None,
        })
    elif reminders and not logs:
        recommendations.append({
            "type": "medication_support",
            "title": "Keep recording each dose",
            "description": "Mark each scheduled dose as taken, skipped or missed so your care team can review your progress.",
            "reason": "You have active medication reminders",
            "content": None,
        })
    # Empty profiles and a routine, fully recorded schedule need no dashboard prompt.
    # Ignore common placeholders and explicitly negated entries rather than treating
    # "none" or "no known allergies" as a positive medical record.
    def recorded_entries(value):
        placeholders = {"", "-", "none", "nil", "n/a", "na", "not applicable", "unknown",
                        "not known", "not recorded", "normal", "healthy", "no", "nka", "nkda"}
        entries = str(value or "").lower().replace(";", ",").replace("\n", ",").split(",")
        return [p.strip() for p in entries if p.strip().rstrip(".") not in placeholders
                and not p.strip().startswith(("no ", "none ", "not ", "negative for ", "denies "))]

    conditions = recorded_entries(profile.chronic_conditions if profile else None)
    allergies = recorded_entries(profile.allergies if profile else None)
    health_context = " ".join(conditions)
    topic_rules = [
        (("diabetes", "blood sugar"), ("diabetes", "blood sugar")),
        (("blood pressure", "hypertension"), ("blood pressure", "hypertension")),
        (("pregnan", "maternal"), ("pregnancy", "maternal")),
        (("child", "infant", "baby"), ("child", "feeding", "vaccin")),
        (("elder", "older"), ("older", "elder")),
    ]
    topics = []
    for needles, terms in topic_rules:
        if any(term in health_context for term in needles):
            topics.extend(terms)
    if topics:
        content_query = db.query(HealthContent).filter(HealthContent.is_published.is_(True))
        content_rows = content_query.filter(HealthContent.language.in_([lang, "en"])).order_by(HealthContent.created_at.desc()).limit(100).all()
        used_ids = set()
        for row in content_rows:
            haystack = ((row.title or "") + " " + (row.tags or "") + " " + (row.body or "")[:500]).lower()
            if not any(term in haystack for term in topics):
                continue
            if row.id in used_ids:
                continue
            used_ids.add(row.id)
            recommendations.append({
                "type": "health_education",
                "title": row.title,
                "description": (row.body or "")[:420],
                "reason": "Related to health information saved in your profile",
                "content": {"id": row.id, "title": row.title, "language": row.language},
            })
            if len([item for item in recommendations if item["type"] == "health_education"]) >= 3:
                break
    if allergies:
        recommendations.insert(0, {
            "type": "profile_safety",
            "title": "Keep your allergy information updated",
            "description": "Your profile lists allergies. Make sure your healthcare worker and treating clinician know about them, and update the profile if anything changes.",
            "reason": "Allergy information is saved in your patient profile",
            "content": None,
        })
    return {
        "patient_id": patient.id,
        "language": lang,
        "medication_summary": {"taken": taken, "skipped": skipped, "missed": missed, "active_reminders": len(reminders)},
        "recommendations": recommendations[:5],
        "disclaimer": "These are general education and follow-up prompts, not diagnosis or treatment instructions. Ask a qualified healthcare professional about medical decisions.",
    }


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
        item = {"id": en.id, "title": en.title, "body": en.body, "category": en.category, "language": "en",
                "translated": False, "machine_translated": False}
        if lang != "en":
            local = db.query(HealthContent).filter(
                HealthContent.language == lang, HealthContent.tags.ilike(f"%key:{_key_of(en.tags)}%"),
                HealthContent.is_published.is_(True)).first()
            if local:
                item.update(id=local.id, title=local.title, body=local.body, language=lang,
                            machine_translated=(local.tags or "").endswith(",mt"))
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

class SpeechIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    language: str = Field(default="bn", min_length=2, max_length=8)


@router.post("/speech")
async def generate_speech(payload: SpeechIn, user: User = Depends(get_current_user)):
    """Generate local Indic-Speak audio when its optional local service is running."""
    language = _lang(payload.language, user.preferred_language)
    if not settings.INDIC_SPEAK_URL:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Local Indic-Speak is not running. Browser speech will be used instead.")
    try:
        async with httpx.AsyncClient(timeout=600.0) as client:
            result = await client.post(
                settings.INDIC_SPEAK_URL,
                json={"text": payload.text.strip(), "language": language},
            )
        if result.status_code >= 400:
            detail = "Local Indic-Speak could not generate audio."
            try:
                detail = result.json().get("detail") or detail
            except ValueError:
                pass
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail[:300])
        return Response(
            content=result.content,
            media_type=result.headers.get("content-type", "audio/wav"),
            headers={"Cache-Control": "no-store", "Content-Disposition": "inline; filename=indic-speak.wav"},
        )
    except httpx.TimeoutException:
        raise HTTPException(status.HTTP_504_GATEWAY_TIMEOUT, "Indic-Speak took too long to generate audio.")
    except httpx.RequestError:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Local Indic-Speak is not available. Browser speech will be used instead.")
