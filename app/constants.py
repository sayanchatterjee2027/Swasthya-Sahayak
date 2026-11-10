from enum import Enum


class Role(str, Enum):
    patient = "patient"
    healthcare_worker = "healthcare_worker"
    admin = "admin"


class Gender(str, Enum):
    male = "male"
    female = "female"
    other = "other"


class WorkerType(str, Enum):
    asha = "asha"
    anm = "anm"
    nurse = "nurse"
    doctor = "doctor"
    pharmacist = "pharmacist"
    other = "other"


class DocumentType(str, Enum):
    prescription = "prescription"
    discharge_summary = "discharge_summary"
    medical_report = "medical_report"
    other = "other"


class ContentCategory(str, Enum):
    preventive = "preventive"
    maternal = "maternal"
    child = "child"
    elderly = "elderly"
    disease = "disease"
    first_aid = "first_aid"
    nutrition = "nutrition"
    faq = "faq"
    general = "general"


class HistoryType(str, Enum):
    condition = "condition"
    surgery = "surgery"
    allergy = "allergy"
    immunization = "immunization"
    family_history = "family_history"
    visit = "visit"
    other = "other"


# Languages the platform supports for translation / voice in later milestones.
SUPPORTED_LANGUAGES = {
    "en": "English",
    "hi": "Hindi",
    "bn": "Bengali",
    "ta": "Tamil",
    "te": "Telugu",
    "mr": "Marathi",
    "gu": "Gujarati",
    "kn": "Kannada",
    "ml": "Malayalam",
    "pa": "Punjabi",
    "or": "Odia",
    "as": "Assamese",
    "ur": "Urdu",
}

# file extension -> allowed content types
ALLOWED_UPLOADS = {
    ".pdf": {"application/pdf"},
    ".jpg": {"image/jpeg"},
    ".jpeg": {"image/jpeg"},
    ".png": {"image/png"},
    ".webp": {"image/webp"},
}
