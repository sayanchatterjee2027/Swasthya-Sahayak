"""Privacy-conscious operational logs. Never store bodies, query strings or raw URLs."""
import logging
import time
from datetime import timedelta
from threading import Lock

from starlette.concurrency import run_in_threadpool
from sqlalchemy.exc import SQLAlchemyError

from .config import settings
from .database import SessionLocal
from .models import ActivityLog, utcnow

RETENTION_DAYS = 90
PAGE_LABELS = {
    "dashboard": "Patient dashboard", "workerOverview": "Worker dashboard",
    "stats": "Admin dashboard", "notifications": "Notifications",
    "appointments": "Appointments", "labs": "Labs & test centres",
    "recordsHome": "Records overview", "patientDirectory": "Patient directory", "workerRecordsHome": "Healthcare Worker Records", "timeline": "Health timeline",
    "prescriptions": "Prescriptions", "discharge": "Discharge summaries",
    "reports": "Reports", "documents": "Documents", "history": "History",
    "reminders": "Reminders", "emergency": "Emergency information",
    "medicationProgress": "Medication progress", "voice": "Voice assistant",
    "profile": "My profile", "content": "Health content", "symptoms": "Symptom guide",
    "sahajjo": "Sahayak AI", "patients": "My patients", "patient": "Patient records",
    "users": "Users Authentication", "workerDirectory": "Worker directory",
    "workerProfiles": "Worker profiles", "workerAssignments": "Assigned patients",
    "workerPermissions": "Permissions", "activityLogs": "Activity logs", "systemMonitoring": "System monitoring",
}
EVENT_TYPES = ("website_view", "page_view", "login_success", "login_failed",
               "logout", "account", "operation", "access_denied")
PUBLIC_ACTIONS = {
    "/auth/patient-registration-requests": "Patient registration request",
    "/auth/worker-registration-requests": "Worker registration request",
    "/auth/register/patient": "Patient registration",
    "/auth/register/healthcare-worker": "Worker registration",
    "/auth/password-reset-requests": "Password reset request",
}
# Only known API route templates, never concrete paths containing record IDs.
ACCOUNT_ACTIONS = {
    "/users/me": "Update account", "/users/me/language": "Change language",
    "/users/me/change-password": "Change password",
    "/patients/me/profile": "Update patient profile",
    "/patients/{patient_id}/profile": "Update patient profile",
    "/workers/me/profile": "Update worker profile",
    "/workers/me/patients": "Create patient",
    "/workers/me/patients/{patient_id}": "Change patient assignment",
    "/admin/accounts": "Create account", "/admin/admins": "Create admin",
    "/admin/users/{user_id}": "Delete account",
    "/admin/users/{user_id}/permissions": "Change account permissions",
    "/admin/users/{user_id}/active": "Change account status",
    "/admin/users/{user_id}/assign-worker": "Assign healthcare worker",
    "/admin/workers/{user_id}/verify": "Change worker verification",
    "/admin/workers/{worker_id}/patients/{patient_id}": "Assign patient",
    "/workers/me/patient-registration-requests/{request_id}/approve": "Approve patient registration",
    "/workers/me/patient-registration-requests/{request_id}/reject": "Reject patient registration",
    "/admin/patient-registration-requests/{request_id}/approve": "Approve patient registration",
    "/admin/patient-registration-requests/{request_id}/reject": "Reject patient registration",
    "/admin/worker-registration-requests/{request_id}/approve": "Approve worker registration",
    "/admin/worker-registration-requests/{request_id}/reject": "Reject worker registration",
    "/password-reset-requests/{request_id}/approve": "Approve password reset",
}
MODULES = {
    "appointments": "Appointments", "prescriptions": "Prescriptions",
    "discharge-summaries": "Discharge summaries", "medical-reports": "Medical reports",
    "documents": "Documents", "history": "Patient history", "reminders": "Reminders",
    "content": "Health content", "facilities": "Facility directory",
    "chat": "Sahayak AI",
}
# Exclude background updates, public map requests, AI prompts and other noisy routes.
EXCLUDED = {"/reminders/push/subscriptions", "/facilities/public-map",
            "/facilities/online-search", "/chat/conversations/{conversation_id}/messages"}
OPERATION_ACTIONS = {
    ("POST", "/appointments"): "Request appointment",
    ("PATCH", "/appointments/{appointment_id}/reschedule"): "Reschedule appointment",
    ("PATCH", "/appointments/{appointment_id}/cancel"): "Cancel appointment",
    ("PATCH", "/appointments/{appointment_id}/status"): "Change appointment status",
    ("POST", "/appointments/doctors"): "Create doctor listing",
    ("PUT", "/appointments/doctors/{doctor_id}"): "Update doctor listing",
    ("POST", "/appointments/doctors/{doctor_id}/slots"): "Publish appointment slots",
    ("DELETE", "/appointments/doctors/{doctor_id}/slots/{slot_id}"): "Remove appointment slot",
    ("POST", "/documents"): "Upload document",
    ("GET", "/documents/{document_id}/download"): "Download document",
    ("POST", "/reminders/{reminder_id}/logs"): "Record dose status",
}
METHOD_LABELS = {"POST": "Submit", "PUT": "Update", "PATCH": "Update", "DELETE": "Delete"}
_prune_lock = Lock()
_last_prune = None


def device_type(request):
    ua = request.headers.get("user-agent", "").lower()
    if not ua:
        return "Unknown"
    if "ipad" in ua or "tablet" in ua or ("android" in ua and "mobile" not in ua):
        return "Tablet"
    if any(value in ua for value in ("mobile", "iphone", "android")):
        return "Mobile"
    if any(value in ua for value in ("windows", "macintosh", "linux", "x11", "cros")):
        return "Desktop"
    return "Unknown"


def record_activity(event_type, action, actor, device, status_code):
    """Use an independent transaction; a logging failure must not break care workflows."""
    global _last_prune
    now = utcnow()
    try:
        with SessionLocal() as db:
            # Indexed cleanup at most once per hour per running process.
            with _prune_lock:
                tick = time.monotonic()
                if _last_prune is None or tick - _last_prune >= 3600:
                    db.query(ActivityLog).filter(
                        ActivityLog.occurred_at < now - timedelta(days=RETENTION_DAYS)
                    ).delete(synchronize_session=False)
                    db.commit()
                    _last_prune = tick
            db.add(ActivityLog(event_type=event_type, action=action, occurred_at=now,
                               actor_id=actor[0] if actor else None,
                               actor_role=actor[1] if actor else None,
                               device=device, status_code=status_code))
            db.commit()
        return True
    except SQLAlchemyError:
        # Do not log SQL or parameters, which could reveal account data.
        logging.getLogger(__name__).warning("Activity log storage unavailable")
        return False


async def activity_middleware(request, call_next):
    response = await call_next(request)
    method, code = request.method, response.status_code
    actor = getattr(request.state, "activity_actor", None)
    event, action = None, None
    # Count server-served HTML navigations, not each image/script or cached offline load.
    if (method == "GET" and request.url.path in ("/app/", "/app/index.html")
            and code in (200, 304)
            and request.headers.get("sec-fetch-mode", "navigate") == "navigate"):
        event, action = "website_view", "Website opened"
    else:
        route = getattr(request.scope.get("route"), "path", "")
        prefix = settings.API_PREFIX
        # Recent FastAPI versions retain the router-relative route template,
        # while older versions expose the full path including API_PREFIX.
        # The actual path is checked only for the API boundary, never stored.
        if not request.url.path.startswith(prefix + "/") or not route.startswith("/"):
            return response
        if route.startswith(prefix + "/"):
            route = route[len(prefix):]
        if route == "/auth/login" and method == "POST":
            event = "login_success" if code == 200 else "login_failed"
            action = "Sign in" if code == 200 else "Unsuccessful sign in"
            if code != 200:
                actor = None
        elif route == "/auth/logout" and method == "POST" and actor:
            event, action = "logout", "Sign out"
        elif route in PUBLIC_ACTIONS and method == "POST":
            event, action = "account", PUBLIC_ACTIONS[route]
        elif route in ACCOUNT_ACTIONS and method in METHOD_LABELS:
            event, action = "account", ACCOUNT_ACTIONS[route]
        elif (method, route) in OPERATION_ACTIONS:
            event, action = "operation", OPERATION_ACTIONS[(method, route)]
        elif route not in EXCLUDED and route.split("/")[1] in MODULES and method in METHOD_LABELS:
            event, action = "operation", METHOD_LABELS[method] + " · " + MODULES[route.split("/")[1]]
        elif code in (401, 403) and (route.startswith("/admin/") or route.split("/")[1] in MODULES):
            event, action = "access_denied", "Restricted API access"
    if event:
        await run_in_threadpool(record_activity, event, action, actor, device_type(request), code)
    return response
