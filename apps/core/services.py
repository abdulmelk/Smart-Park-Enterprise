from .models import AuditLog


def audit(user, action, entity, details=""):
    """Write one audit entry. `entity` is any saved model instance."""
    return AuditLog.objects.create(
        user=user if getattr(user, "is_authenticated", False) else None,
        action=action,
        entity_type=entity.__class__.__name__,
        entity_id=str(entity.pk),
        details=details,
    )


def normalize_plate(value: str) -> str:
    return "".join(ch for ch in (value or "") if ch.isalnum()).upper()
