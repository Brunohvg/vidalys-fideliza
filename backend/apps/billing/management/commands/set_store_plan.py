"""Define plano e situação de assinatura de uma loja. Só superusuário.

É assim que os primeiros clientes entram: Pix conferido à mão, você registra
aqui. Nada neste comando mexe em saldo de cliente.
"""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.tenants.models import Tenant
from apps.billing.access import snapshot
from apps.billing.models import Plan, Subscription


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

        subscription = Subscription.objects.filter(tenant=tenant).select_related("plan").first()
        if subscription is None and not options["plan"]:
            raise CommandError("Loja ainda não tem assinatura: informe --plan.")
        plan = subscription.plan if subscription else None
        if options["plan"]:
            plan = Plan.objects.filter(code=options["plan"], active=True).first()
            if plan is None:
                raise CommandError("Plano não encontrado ou inativo.")

        now = timezone.now()
        fields = {"plan": plan, "note": options["note"][:200]}
        if options["provider"]:
            fields["provider"] = options["provider"]
        if options["state"]:
            fields["state"] = options["state"]
            fields["canceled_at"] = now if options["state"] == Subscription.State.CANCELED else None
        if options["trial_days"] is not None:
            fields["trial_ends_at"] = now + timedelta(days=options["trial_days"])
            fields.setdefault("state", Subscription.State.TRIALING)
        if options["paid_until"]:
            try:
                end = timezone.datetime.fromisoformat(options["paid_until"])
            except ValueError as exc:
                raise CommandError("Use AAAA-MM-DD em --paid-until.") from exc
            fields["current_period_end"] = timezone.make_aware(
                end, timezone.get_current_timezone()) if timezone.is_naive(end) else end
            fields.setdefault("state", Subscription.State.ACTIVE)

        if not options["confirm"]:
            self.stdout.write("Nada mudou. Revise e rode de novo com --confirm:")
            self.stdout.write(f"  loja: {tenant.slug}")
            for key, value in fields.items():
                self.stdout.write(f"  {key}: {value}")
            return

        if subscription is None:
            Subscription.objects.create(tenant=tenant, **fields)
        else:
            for key, value in fields.items():
                setattr(subscription, key, value)
            subscription.save()
        state = snapshot(tenant)
        self.stdout.write(self.style.SUCCESS(
            f"{tenant.slug}: {state['plan']['name']} · {state['state_label']} · "
            f"concede crédito novo: {'sim' if state['grants_allowed'] else 'não'}"))
        self.stdout.write("Resgate, estorno e extrato das clientes seguem funcionando em qualquer estado.")
