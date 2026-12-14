import re
from datetime import date, datetime, timezone
from datetime import date as DateType
from typing import Annotated, List, Literal, Optional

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
    Role,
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


class WorkerSignupProfile(WorkerProfileIn):
    facility_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    registration_number: Optional[Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)]] = None
    village: Optional[Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)]] = None
    district: Optional[Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)]] = None
    state: Optional[Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)]] = None
    languages_spoken: Optional[List[LanguageCode]] = Field(default=None, max_length=20)


class WorkerRegistrationRequestCreate(UserBase):
    password: Password
    profile: WorkerSignupProfile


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


class AdminWorkerRecordsOut(BaseModel):
    worker: UserDetailOut
    patients: List[UserOut]
    permissions: Optional[List[str]] = None
    can_edit_permissions: bool


class AppointmentTime(BaseModel):
    scheduled_at: datetime

    @field_validator("scheduled_at")
    @classmethod
    def aware_future_time(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Choose a date and time with a timezone")
        value = value.astimezone(timezone.utc)
        if value <= datetime.now(timezone.utc):
            raise ValueError("Choose a future appointment date and time")
        return value


class AppointmentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    slot_id: int = Field(gt=0)
    visit_reason: Optional[Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]] = None


class AppointmentReschedule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    slot_id: int = Field(gt=0)


class AppointmentDoctorInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]
    specialty: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    facility_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    qualification: Optional[Annotated[str, StringConstraints(strip_whitespace=True, max_length=150)]] = None
    address: Optional[Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]] = None
    registration_number: Optional[Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)]] = None
    is_active: bool = True


class AppointmentSlotsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    starts_at: datetime
    ends_at: datetime
    duration_minutes: int = Field(ge=5, le=120)

    @field_validator("starts_at", "ends_at")
    @classmethod
    def aware_times(cls, value):
        return AppointmentTime.aware_future_time(value)

    @model_validator(mode="after")
    def validate_range(self):
        seconds = (self.ends_at - self.starts_at).total_seconds()
        if seconds <= 0 or seconds > 24 * 3600 or seconds % (self.duration_minutes * 60):
            raise ValueError("Choose a time range up to 24 hours that divides into complete appointment slots")
        if seconds // (self.duration_minutes * 60) > 96:
            raise ValueError("Publish at most 96 slots at once")
        return self


class AppointmentStaffUpdate(BaseModel):
    status: Literal["confirmed", "declined", "cancelled", "completed", "no_show"]
    staff_note: Optional[Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]] = None


class AppointmentOut(ORMModel):
    id: int
    patient_id: int
    patient_name: str
    doctor_id: Optional[int] = None
    slot_id: Optional[int] = None
    doctor_name: str
    facility_name: str
    specialty: Optional[str] = None
    visit_reason: Optional[str] = None
    scheduled_at: datetime
    status: Literal["requested", "confirmed", "declined", "cancelled", "completed", "no_show"]
    previous_scheduled_at: Optional[datetime] = None
    staff_note: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    @field_validator("scheduled_at", "previous_scheduled_at", "created_at", "updated_at")
    @classmethod
    def utc_time(cls, value):
        if value is None:
            return None
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


class AppointmentListOut(BaseModel):
    items: List[AppointmentOut]
    can_manage: bool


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
    uploaded_by_name: Optional[str] = None
    uploaded_by_role: Optional[str] = None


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
    worker_id: Optional[int] = None
    worker_name: Optional[str] = None
    worker_is_active: Optional[bool] = None
    is_verified: Optional[bool] = None
    worker_type: Optional[str] = None

    @classmethod
    def from_user(cls, user):
        data = UserOut.model_validate(user).model_dump()
        profile = user.worker_profile if user.role == Role.healthcare_worker.value else None
        verification = bool(profile and profile.is_verified) if user.role == Role.healthcare_worker.value else None
        return cls(**data, password_hash_preview=(user.hashed_password or "")[:15] + "...",
                   is_verified=verification, worker_type=profile.worker_type if profile else None)


class AdminCreate(UserBase):
    """Body for creating a new admin account (admins only)."""

    password: Password


# ---------- Milestone 3: medication reminders ----------
class MedicationReminderCreate(BaseModel):
    patient_id: Optional[int] = None
    medicine_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    dosage: Optional[Annotated[str, StringConstraints(max_length=100)]] = None
    instructions: Optional[str] = None
    reminder_time: Annotated[str, StringConstraints(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")]
    days_of_week: List[int] = Field(default_factory=lambda: list(range(7)), min_length=1, max_length=7)
    start_date: date = Field(default_factory=date.today)
    end_date: Optional[date] = None
    timezone_name: Annotated[str, StringConstraints(min_length=1, max_length=64)] = "Asia/Kolkata"
    caregiver_alert_enabled: bool = False

    @field_validator("days_of_week")
    @classmethod
    def valid_weekdays(cls, value):
        if len(set(value)) != len(value) or any(day < 0 or day > 6 for day in value):
            raise ValueError("days_of_week must contain unique values from 0 (Monday) to 6 (Sunday)")
        return sorted(value)

    @model_validator(mode="after")
    def valid_dates(self):
        if self.end_date and self.end_date < self.start_date:
            raise ValueError("end_date cannot be before start_date")
        return self


class MedicationReminderUpdate(BaseModel):
    medicine_name: Optional[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]] = None
    dosage: Optional[str] = None
    instructions: Optional[str] = None
    reminder_time: Optional[Annotated[str, StringConstraints(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")]] = None
    days_of_week: Optional[List[int]] = Field(default=None, min_length=1, max_length=7)
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    timezone_name: Optional[Annotated[str, StringConstraints(min_length=1, max_length=64)]] = None
    caregiver_alert_enabled: Optional[bool] = None
    is_active: Optional[bool] = None

    @field_validator("days_of_week")
    @classmethod
    def valid_update_weekdays(cls, value):
        if value is not None and (len(set(value)) != len(value) or any(day < 0 or day > 6 for day in value)):
            raise ValueError("days_of_week must contain unique values from 0 (Monday) to 6 (Sunday)")
        return sorted(value) if value is not None else value


class MedicationReminderOut(ORMModel):
    id: int
    patient_id: int
    created_by_id: Optional[int] = None
    medicine_name: str
    dosage: Optional[str] = None
    instructions: Optional[str] = None
    reminder_time: str
    days_of_week: List[int]
    start_date: date
    end_date: Optional[date] = None
    timezone_name: str
    caregiver_alert_enabled: bool
    is_active: bool
    created_at: datetime

    @field_validator("days_of_week", mode="before")
    @classmethod
    def parse_weekdays(cls, value):
        if isinstance(value, str):
            return [int(day) for day in value.split(",") if day != ""]
        return value


class HealthcareFacilityCreate(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=200)]
    facility_type: Annotated[str, StringConstraints(pattern=r"^(hospital|phc|chc|clinic|health_center|diagnostic_center|pharmacy|ambulance)$")] = "hospital"
    phone: Optional[Phone] = None
    emergency_phone: Optional[Phone] = None
    address: Optional[str] = None
    village: Optional[str] = None
    district: Optional[str] = None
    state: Optional[str] = None
    pin_code: Optional[Annotated[str, StringConstraints(pattern=r"^[0-9]{6}$")]] = None
    services: Optional[str] = None
    opening_hours: Optional[str] = None
    latitude: Optional[float] = Field(None, ge=-90, le=90)
    longitude: Optional[float] = Field(None, ge=-180, le=180)
    is_active: bool = True

    @model_validator(mode="after")
    def coordinates_together(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("latitude and longitude must be supplied together")
        return self


class HealthcareFacilityUpdate(BaseModel):
    name: Optional[Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=200)]] = None
    facility_type: Optional[Annotated[str, StringConstraints(pattern=r"^(hospital|phc|chc|clinic|health_center|diagnostic_center|pharmacy|ambulance)$")]] = None
    phone: Optional[Phone] = None
    emergency_phone: Optional[Phone] = None
    address: Optional[str] = None
    village: Optional[str] = None
    district: Optional[str] = None
    state: Optional[str] = None
    pin_code: Optional[Annotated[str, StringConstraints(pattern=r"^[0-9]{6}$")]] = None
    services: Optional[str] = None
    opening_hours: Optional[str] = None
    latitude: Optional[float] = Field(None, ge=-90, le=90)
    longitude: Optional[float] = Field(None, ge=-180, le=180)
    is_active: Optional[bool] = None

    @model_validator(mode="after")
    def coordinates_together(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("latitude and longitude must be supplied together")
        return self


class HealthcareFacilityOut(ORMModel):
    id: int
    name: str
    facility_type: str
    phone: Optional[str] = None
    emergency_phone: Optional[str] = None
    address: Optional[str] = None
    village: Optional[str] = None
    district: Optional[str] = None
    state: Optional[str] = None
    pin_code: Optional[str] = None
    services: Optional[str] = None
    opening_hours: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    is_active: bool
    created_by_id: Optional[int] = None
    created_at: datetime
    distance_km: Optional[float] = None


class PushSubscriptionIn(BaseModel):
    endpoint: Annotated[str, StringConstraints(strip_whitespace=True, min_length=20, max_length=2048)]
    p256dh: Annotated[str, StringConstraints(min_length=16, max_length=255)]
    auth: Annotated[str, StringConstraints(min_length=8, max_length=255)]


class PushSubscriptionDelete(BaseModel):
    endpoint: Annotated[str, StringConstraints(strip_whitespace=True, min_length=20, max_length=2048)]


class MedicationDoseLogCreate(BaseModel):
    scheduled_for: datetime
    status: Annotated[str, StringConstraints(pattern=r"^(taken|skipped|missed)$")]
    note: Optional[str] = None


class MedicationDoseLogOut(ORMModel):
    id: int
    reminder_id: int
    patient_id: int
    scheduled_for: datetime
    status: str
    note: Optional[str] = None
    recorded_by_id: Optional[int] = None
    created_at: datetime


class ManagedAccountCreate(UserBase):
    password: Password
    role: str
    worker_id: Optional[int] = None
    worker_type: Optional[str] = None
    facility_name: Optional[str] = None
    permissions: List[str] = Field(default_factory=list)


class PermissionUpdate(BaseModel):
    permissions: List[str]


class PasswordResetRequestCreate(BaseModel):
    phone_or_email: str


class PatientRegistrationRequestCreate(UserBase):
    password: Password
    worker_id: int
    profile: Optional[PatientProfileIn] = None
