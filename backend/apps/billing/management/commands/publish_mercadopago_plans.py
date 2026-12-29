"""Publica os planos da plataforma no Mercado Pago. Só superusuário.

Publicar um plano cria um produto cobrável de verdade do outro lado. Por isso
este comando segue o mesmo desenho do `set_store_plan`: sem `--confirm` ele não
grava nada, só mostra o que faria.

Duas defesas que valem a pena explicar:

1. **Plano já publicado é pulado.** Rodar duas vezes não cria plano duplicado no
   Mercado Pago — e plano duplicado lá é cobrança duplicada aqui. Para mudar
   preço de um plano que já existe, é preciso pedir `--republish` de propósito.
2. **Sem token, para antes de começar.** Em vez de falhar no meio e deixar
   metade dos planos publicados.
"""
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from apps.billing import mercadopago
from apps.billing.models import Plan


class Command(BaseCommand):
    help = "Publica os planos ativos no Mercado Pago (idempotente)."

    def add_arguments(self, parser):
        parser.add_argument("--plan", help="código de um plano; o padrão é todos os ativos")
        parser.add_argument("--by", required=True, help="username do superusuário responsável")
        parser.add_argument("--republish", action="store_true",
                            help="reenvia plano JÁ publicado (muda preço lá). Use com cuidado.")
        parser.add_argument("--confirm", action="store_true", help="confirma a publicação")

    def handle(self, *args, **options):
        actor = get_user_model().objects.filter(username=options["by"]).first()
        if actor is None or not (actor.is_active and actor.is_superuser):
            raise CommandError("Responsável precisa ser superusuário ativo.")
        if not mercadopago.configured():
            raise CommandError(
                "FIDELIZA_MERCADOPAGO_ACCESS_TOKEN não está no ambiente. "
                "Sem credencial não há o que publicar.")

        plans = Plan.objects.filter(active=True)
        if options["plan"]:
            plans = plans.filter(code=options["plan"])
            if not plans.exists():
                raise CommandError("Plano não encontrado ou inativo.")

        pending, skipped = [], []
        for plan in plans:
            (skipped if plan.mercadopago_plan_id and not options["republish"]
             else pending).append(plan)

        for plan in skipped:
            self.stdout.write(f"  já publicado, pulando: {plan.code} ({plan.name})")

        if not pending:
            self.stdout.write(self.style.SUCCESS("Nada a publicar: todos os planos já estão lá."))
            return

        if not options["confirm"]:
            self.stdout.write("Nada foi publicado. Revise e rode de novo com --confirm:")
            for plan in pending:
                verbo = "republicar" if plan.mercadopago_plan_id else "criar"
                self.stdout.write(
                    f"  {verbo}: {plan.code} · {plan.name} · "
                    f"R$ {plan.price_cents / 100:.2f}/mês")
            return

        for plan in pending:
            try:
                plan_id = mercadopago.publish_plan(plan)
            except mercadopago.MercadoPagoError as exc:
                # Para no primeiro erro: seguir publicando às cegas depois de uma
                # recusa é como o operador acaba sem saber o que foi e o que não foi.
                raise CommandError(f"{plan.code}: {exc}") from exc
            self.stdout.write(self.style.SUCCESS(f"  publicado: {plan.code} -> {plan_id}"))

        self.stdout.write(self.style.SUCCESS(
            f"{len(pending)} plano(s) publicado(s) por {actor.username}."))
        self.stdout.write("A tela de assinatura passa a oferecer cartão para esses planos.")
