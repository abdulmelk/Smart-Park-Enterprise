from django.core.management.base import BaseCommand

from apps.core.roles import setup_roles


class Command(BaseCommand):
    help = "Create/refresh the four role groups and their permissions"

    def handle(self, *a, **kw):
        setup_roles()
        self.stdout.write(self.style.SUCCESS("Roles ready: Admin, Manager, Operator, Cashier"))
