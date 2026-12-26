"""Muda o modo de operação de UMA loja (teste <-> comercial). Só superusuário, com confirmação.

Uso no servidor (Coolify → serviço api → Terminal):
    python manage.py set_store_operation --tenant <slug> --mode commercial --actor <usuario> --confirm COMMERCIAL
    python manage.py set_store_operation --tenant <slug> --mode test --actor <usuario> --confirm TEST

A regra em si mora em `apps.sales.operations.set_operation_mode`, que o painel do
operador também chama. Aqui ficam só a conferência da confirmação e a saída.
"""
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from apps.sales.operations import OperationError, set_operation_mode
from apps.sales.policy import COMMERCIAL, TEST
from apps.tenants.models import Tenant


class Command(BaseCommand):
    help = "Define o modo de operação do clube de uma loja: test ou commercial."

    def add_arguments(self, parser):
        parser.add_argument("--tenant", required=True, help="slug da loja")
        parser.add_argument("--mode", required=True, choices=[TEST, COMMERCIAL])
        parser.add_argument("--actor", required=True, help="usuário superusuário que aprova")
        parser.add_argument("--confirm", required=True, help="COMMERCIAL ou TEST, igual ao modo")

    def handle(self, *args, **opts):
        mode = opts["mode"]
        if opts["confirm"] != mode.upper():
            raise CommandError(f"Confirmação incorreta: use --confirm {mode.upper()}")
        actor = get_user_model().objects.filter(
            username=opts["actor"], is_active=True, is_superuser=True).first()
        if actor is None:
            raise CommandError("Quem aprova precisa ser superusuário ativo.")
        tenant = Tenant.objects.filter(slug=opts["tenant"]).first()
        if tenant is None:
            raise CommandError("Loja não encontrada.")
        try:
            set_operation_mode(tenant, mode, actor)
        except OperationError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(f"{tenant.slug}: modo {mode}."))
