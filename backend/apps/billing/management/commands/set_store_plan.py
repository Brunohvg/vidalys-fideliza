"""Define plano e situação de assinatura de uma loja. Só superusuário.

É assim que os primeiros clientes entram: Pix conferido à mão, você registra
aqui. Nada neste comando mexe em saldo de cliente.
"""
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from apps.tenants.models import Tenant
from apps.billing.access import snapshot
from apps.billing.operations import (BillingOperationError, planned_changes,
                                     set_subscription)
from apps.billing.models import Subscription


class Command(BaseCommand):
    help = "Define o plano e a situação da assinatura de uma loja."

    def add_arguments(self, parser):
        parser.add_argument("--tenant", required=True, help="slug ou id da loja")
        parser.add_argument("--plan", help="código do plano")
        parser.add_argument("--state", choices=[s.value for s in Subscription.State])
        parser.add_argument("--provider", choices=[p.value for p in Subscription.Provider])
        parser.add_argument("--trial-days", type=int, help="dias de teste a partir de agora")
        parser.add_argument("--paid-until", help="fim do período pago, AAAA-MM-DD")
        parser.add_argument("--note", default="", help="por que, para auditoria")
        parser.add_argument("--by", required=True, help="username do superusuário responsável")
        parser.add_argument("--confirm", action="store_true", help="confirma a mudança")

    def handle(self, *args, **options):
        actor = get_user_model().objects.filter(username=options["by"]).first()
        if actor is None or not actor.is_superuser:
            raise CommandError("Responsável precisa ser superusuário existente.")
        tenant = (Tenant.objects.filter(slug=options["tenant"]).first()
                  or Tenant.objects.filter(pk__iexact=options["tenant"]).first())
        if tenant is None:
            raise CommandError("Loja não encontrada.")

        changes = {"plan_code": options["plan"], "state": options["state"],
                   "provider": options["provider"], "trial_days": options["trial_days"],
                   "paid_until": options["paid_until"], "note": options["note"]}
        try:
            if not options["confirm"]:
                _, fields = planned_changes(tenant, **changes)
                self.stdout.write("Nada mudou. Revise e rode de novo com --confirm:")
                self.stdout.write(f"  loja: {tenant.slug}")
                for key, value in fields.items():
                    self.stdout.write(f"  {key}: {value}")
                return
            set_subscription(tenant, actor, **changes)
        except BillingOperationError as exc:
            raise CommandError(str(exc)) from exc

        state = snapshot(tenant)
        self.stdout.write(self.style.SUCCESS(
            f"{tenant.slug}: {state['plan']['name']} · {state['state_label']} · "
            f"concede crédito novo: {'sim' if state['grants_allowed'] else 'não'}"))
        self.stdout.write("Resgate, estorno e extrato das clientes seguem funcionando em qualquer estado.")
