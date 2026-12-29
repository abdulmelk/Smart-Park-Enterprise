from django.utils.translation import gettext_lazy as _
from django.apps import AppConfig
from django.core.checks import Error, register
from django.db.models.signals import post_migrate


@register()   # UI 5.3: fail loudly before a deployment adopts a Redis cache the server cannot reach
def redis_cache_reachable(app_configs, **kwargs):
    from django.conf import settings
    if "redis" not in settings.CACHES["default"]["BACKEND"].lower():
        return []                                    # file-based (or any non-Redis) default: nothing to probe
    try:
        from django_redis import get_redis_connection
        get_redis_connection().ping()
    except Exception as exc:                          # unreachable host/port, auth failure, lib missing...
        return [Error("Redis cache is configured but unreachable: %s" % exc,
                      id="smartpark.E001",
                      hint="Start redis-server (or fix DJANGO_REDIS_URL / its credentials); "
                           "until then the deployment falls back to the default file-based cache.")]
    return []


class CoreConfig(AppConfig):
    name = "apps.core"
    verbose_name = _("النواة")

    def ready(self):
        from .roles import setup_roles

        def _handler(sender, **kwargs):
            setup_roles()

        post_migrate.connect(_handler, sender=self, dispatch_uid="smartpark_setup_roles")
