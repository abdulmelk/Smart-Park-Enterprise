from apps.currency.services import get_current_rate


def app_context(request):
    ctx = {"pending_payments": 0, "exchange_rate": get_current_rate()}
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated and user.has_perm("core.view_sessions"):
        from apps.parksessions.models import ParkingSession
        ctx["pending_payments"] = ParkingSession.objects.filter(
            status=ParkingSession.Status.PENDING_PAYMENT).count()
    return ctx
