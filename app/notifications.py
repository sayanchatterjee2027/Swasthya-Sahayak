"""Create portal alerts in the same transaction as their originating update."""
from datetime import timedelta

from .constants import Role
from .deps import user_has_permission
from .models import PatientWorkerLink, PortalNotification, User, utcnow

RETENTION = timedelta(days=7)


def notify_user(db, recipient_id, title, message, route, category="account", patient_id=None):
    recipient = db.get(User, recipient_id)
    if recipient is None or recipient.role not in (Role.patient.value, Role.healthcare_worker.value):
        return
    db.add(PortalNotification(recipient_id=recipient_id, patient_id=patient_id, category=category,
                              title=title, message=message, route=route))


def notify_admins(db, title, message, route="users", category="account", permission=None, actor_id=None):
    """Create independent alerts for active administrators who can review the update."""
    admins = db.query(User).filter_by(role=Role.admin.value, is_active=True)
    for admin in admins:
        if admin.id == actor_id or (permission and not user_has_permission(db, admin, permission)):
            continue
        db.add(PortalNotification(recipient_id=admin.id, category=category, title=title,
                                  message=message, route=route))


def notify_patient_team(db, patient_id, actor, title, route, category="records", include_actor=False):
    """Send to the patient and authorized assigned workers, not unrelated accounts."""
    actor_id = actor.id if actor else None
    if include_actor or patient_id != actor_id:
        notify_user(db, patient_id, title, "There is an update in your health portal.", route, category)
    links = db.query(PatientWorkerLink).filter_by(patient_id=patient_id).all()
    for link in links:
        worker = db.get(User, link.worker_id)
        if worker and worker.is_active and (include_actor or worker.id != actor_id) and user_has_permission(db, worker, "view_assigned_patients"):
            notify_user(db, worker.id, title, "There is an update for an assigned patient.", route, category, patient_id)


def purge_expired(db):
    return db.query(PortalNotification).filter(
        PortalNotification.created_at <= utcnow() - RETENTION
    ).delete(synchronize_session=False)
