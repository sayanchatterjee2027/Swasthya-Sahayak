import re
from datetime import date, datetime
from datetime import date as DateType
from typing import Annotated, List, Optional

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from .constants import (
    SUPPORTED_LANGUAGES,
    ContentCategory,
    DocumentType,
    Gender,
    HistoryType,
    WorkerType,
)


# ---------- reusable field types ----------
def _clean_phone(v):
    if isinstance(v, str):
        return re.sub(r"[\s\-()]", "", v)
    return v


def _check_language(v: str) -> str:
    v = v.lower()
    if v not in SUPPORTED_LANGUAGES:
        raise ValueError(f"Unsupported language '{v}'. Supported: {', '.join(SUPPORTED_LANGUAGES)}")
    return v


def _empty_to_none(v):
    if isinstance(v, str) and not v.strip():
        return None
    return v


Phone = Annotated[str, BeforeValidator(_clean_phone), StringConstraints(pattern=r"^\+?[0-9]{10,15}$")]
LanguageCode = Annotated[str, AfterValidator(_check_language)]
OptionalEmail = Annotated[Optional[EmailStr], BeforeValidator(_empty_to_none)]
Password = Annotated[str, StringConstraints(min_length=8, max_length=64)]


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- profiles ----------
class PatientProfileIn(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    date_of_birth: Optional[date] = None
    gender: Optional[Gender] = None
    blood_group: Optional[Annotated[str, StringConstraints(pattern=r"^(A|B|AB|O)[+-]$")]] = None
    address: Optional[str] = None
    village: Optional[str] = None
    district: Optional[str] = None
    state: Optional[str] = None
    pin_code: Optional[Annotated[str, StringConstraints(pattern=r"^[0-9]{6}$")]] = None
    allergies: Optional[str] = None
    chronic_conditions: Optional[str] = None
    emergency_contact_name: Optional[str] = None
    emergency_contact_phone: Optional[Phone] = None
    caregiver_name: Optional[str] = None
    caregiver_phone: Optional[Phone] = None

    @field_validator("date_of_birth")
    @classmethod
    def dob_not_future(cls, v):
        if v and v > date.today():
            raise ValueError("date_of_birth cannot be in the future")
        return v


class PatientProfileOut(ORMModel, PatientProfileIn):
    id: int
    user_id: int
    # Output must not re-validate stored values strictly
    blood_group: Optional[str] = None
    pin_code: Optional[str] = None
    gender: Optional[str] = None
    emergency_contact_phone: Optional[str] = None
    caregiver_phone: Optional[str] = None


class WorkerProfileIn(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    worker_type: WorkerType = WorkerType.other
    registration_number: Optional[str] = None
    facility_name: Optional[str] = None
    village: Optional[str] = None
    district: Optional[str] = None
    state: Optional[str] = None
    languages_spoken: Optional[List[LanguageCode]] = None


class WorkerProfileOut(ORMModel):
    id: int
    user_id: int
    worker_type: str
    registration_number: Optional[str] = None
    facility_name: Optional[str] = None
    village: Optional[str] = None
    district: Optional[str] = None
    state: Optional[str] = None
    languages_spoken: Optional[List[str]] = None
    is_verified: bool

    @field_validator("languages_spoken", mode="before")
    @classmethod
    def split_langs(cls, v):
        if isinstance(v, str):
            return [x for x in v.split(",") if x]
        return v


# ---------- users / auth ----------
class UserBase(BaseModel):
    full_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=150)]
    phone: Phone
    email: OptionalEmail = None
    preferred_language: LanguageCode = "en"


class PatientRegister(UserBase):
    password: Password
    profile: Optional[PatientProfileIn] = None


class WorkerRegister(UserBase):
    password: Password
    profile: Optional[WorkerProfileIn] = None


class UserOut(ORMModel):
    id: int
    full_name: str
    phone: str
    email: Optional[str] = None
    role: str
    preferred_language: str
    is_active: bool
    created_at: datetime


class UserDetailOut(UserOut):
    patient_profile: Optional[PatientProfileOut] = None
    worker_profile: Optional[WorkerProfileOut] = None


class UserUpdate(BaseModel):
    full_name: Optional[Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=150)]] = None
    phone: Optional[Phone] = None
    email: OptionalEmail = None
    preferred_language: Optional[LanguageCode] = None


class LanguageUpdate(BaseModel):
    preferred_language: LanguageCode


class PasswordChange(BaseModel):
    current_password: str
    new_password: Password


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


# ---------- documents ----------
class DocumentOut(ORMModel):
    id: int
    patient_id: int
    uploaded_by_id: Optional[int] = None
    document_type: str
    original_filename: str
    content_type: str
    size_bytes: int
    description: Optional[str] = None
    created_at: datetime


# ---------- prescriptions ----------
class PrescriptionItemIn(BaseModel):
    medicine_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    dosage: Optional[str] = None
    frequency: Optional[str] = None
    duration_days: Optional[int] = Field(default=None, ge=1, le=3650)
    timing: Optional[str] = None
    instructions: Optional[str] = None


class PrescriptionItemOut(ORMModel):
    id: int
    medicine_name: str
    dosage: Optional[str] = None
    frequency: Optional[str] = None
    duration_days: Optional[int] = None
    timing: Optional[str] = None
    instructions: Optional[str] = None


class PrescriptionCreate(BaseModel):
    patient_id: Optional[int] = None  # defaults to the logged-in patient
    document_id: Optional[int] = None
    doctor_name: Optional[str] = None
    hospital_name: Optional[str] = None
    prescribed_date: date = Field(default_factory=date.today)
    diagnosis: Optional[str] = None
    notes: Optional[str] = None
    original_language: LanguageCode = "en"
    items: List[PrescriptionItemIn] = Field(default_factory=list)


class PrescriptionUpdate(BaseModel):
    document_id: Optional[int] = None
    doctor_name: Optional[str] = None
    hospital_name: Optional[str] = None
    prescribed_date: Optional[date] = None
    diagnosis: Optional[str] = None
    notes: Optional[str] = None
    original_language: Optional[LanguageCode] = None
    items: Optional[List[PrescriptionItemIn]] = None  # if given, replaces all items


class PrescriptionOut(ORMModel):
    id: int
    patient_id: int
    recorded_by_id: Optional[int] = None
    document_id: Optional[int] = None
    doctor_name: Optional[str] = None
    hospital_name: Optional[str] = None
    prescribed_date: date
    diagnosis: Optional[str] = None
    notes: Optional[str] = None
    original_language: str
    created_at: datetime
    items: List[PrescriptionItemOut] = []


# ---------- discharge summaries ----------
class DischargeCreate(BaseModel):
    patient_id: Optional[int] = None
    document_id: Optional[int] = None
    hospital_name: Optional[str] = None
    doctor_name: Optional[str] = None
    admission_date: Optional[date] = None
    discharge_date: date = Field(default_factory=date.today)
    diagnosis: Optional[str] = None
    treatment_summary: Optional[str] = None
    medications_on_discharge: Optional[str] = None
    follow_up_instructions: Optional[str] = None
    follow_up_date: Optional[date] = None
    original_language: LanguageCode = "en"

    @model_validator(mode="after")
    def check_dates(self):
        if self.admission_date and self.discharge_date < self.admission_date:
            raise ValueError("discharge_date cannot be before admission_date")
        return self


class DischargeUpdate(BaseModel):
    document_id: Optional[int] = None
    hospital_name: Optional[str] = None
    doctor_name: Optional[str] = None
    admission_date: Optional[date] = None
    discharge_date: Optional[date] = None
    diagnosis: Optional[str] = None
    treatment_summary: Optional[str] = None
    medications_on_discharge: Optional[str] = None
    follow_up_instructions: Optional[str] = None
    follow_up_date: Optional[date] = None
    original_language: Optional[LanguageCode] = None


class DischargeOut(ORMModel):
    id: int
    patient_id: int
    recorded_by_id: Optional[int] = None
    document_id: Optional[int] = None
    hospital_name: Optional[str] = None
    doctor_name: Optional[str] = None
    admission_date: Optional[date] = None
    discharge_date: date
    diagnosis: Optional[str] = None
    treatment_summary: Optional[str] = None
    medications_on_discharge: Optional[str] = None
    follow_up_instructions: Optional[str] = None
    follow_up_date: Optional[date] = None
    original_language: str
    created_at: datetime


# ---------- medical reports ----------
class ReportCreate(BaseModel):
    patient_id: Optional[int] = None
    document_id: Optional[int] = None
    report_type: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)]
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=200)]
    report_date: date = Field(default_factory=date.today)
    lab_name: Optional[str] = None
    findings: Optional[str] = None
    summary: Optional[str] = None
    original_language: LanguageCode = "en"


class ReportUpdate(BaseModel):
    document_id: Optional[int] = None
    report_type: Optional[str] = None
    title: Optional[str] = None
    report_date: Optional[date] = None
    lab_name: Optional[str] = None
    findings: Optional[str] = None
    summary: Optional[str] = None
    original_language: Optional[LanguageCode] = None


class ReportOut(ORMModel):
    id: int
    patient_id: int
    recorded_by_id: Optional[int] = None
    document_id: Optional[int] = None
    report_type: str
    title: str
    report_date: date
    lab_name: Optional[str] = None
    findings: Optional[str] = None
    summary: Optional[str] = None
    original_language: str
    created_at: datetime


# ---------- health content ----------
class ContentCreate(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=250)]
    body: Annotated[str, StringConstraints(min_length=1)]
    category: ContentCategory = ContentCategory.general
    language: LanguageCode = "en"
    tags: Optional[List[str]] = None
    is_published: bool = True


class ContentUpdate(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    title: Optional[str] = None
    body: Optional[str] = None
    category: Optional[ContentCategory] = None
    language: Optional[LanguageCode] = None
    tags: Optional[List[str]] = None
    is_published: Optional[bool] = None


class ContentOut(ORMModel):
    id: int
    created_by_id: Optional[int] = None
    title: str
    body: str
    category: str
    language: str
    tags: Optional[List[str]] = None
    is_published: bool
    created_at: datetime

    @field_validator("tags", mode="before")
    @classmethod
    def split_tags(cls, v):
        if isinstance(v, str):
            return [t for t in v.split(",") if t]
        return v


# ---------- patient history ----------
class HistoryCreate(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    patient_id: Optional[int] = None
    entry_type: HistoryType
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=200)]
    description: Optional[str] = None
    event_date: Optional[date] = None


class HistoryOut(ORMModel):
    id: int
    patient_id: int
    recorded_by_id: Optional[int] = None
    entry_type: str
    title: str
    description: Optional[str] = None
    event_date: Optional[date] = None
    created_at: datetime


class TimelineItem(BaseModel):
    kind: str  # history | prescription | discharge_summary | medical_report | document
    id: int
    title: str
    date: Optional[DateType] = None
    summary: Optional[str] = None


class AdminUserOut(UserOut):
    """User row for the admin portal.

    Shows only the start of the stored password hash (proof that it is hashed),
    never the full hash.
    """

    password_hash_preview: str = ""

    @classmethod
    def from_user(cls, user):
        data = UserOut.model_validate(user).model_dump()
        return cls(**data, password_hash_preview=(user.hashed_password or "")[:15] + "...")


class AdminCreate(UserBase):
    """Body for creating a new admin account (admins only)."""

    password: Password
