"""Os três planos. Sem isto a tabela está vazia e a tela de assinatura não tem o que mostrar.

Preço por faixa de participantes ativos, não por pedido nem por faturamento: é o
que o lojista consegue prever antes de assinar, e é o que cresce junto com o
valor que ele recebe.

O teto de participantes é AVISO, nunca bloqueio (ver access.over_plan_limit):
cortar o clube de quem cresceu puniria justamente o lojista com resultado.
"""
from django.db import migrations

PLANS = [
    ("start", "Start", 7900, 300),
    ("pro", "Pro", 14900, 1500),
    ("max", "Max", 29900, None),
]


def seed(apps, schema_editor):
    Plan = apps.get_model("billing", "Plan")
    for code, name, price_cents, max_participants in PLANS:
        Plan.objects.update_or_create(
            code=code,
            defaults={"name": name, "price_cents": price_cents,
                      "max_participants": max_participants, "active": True},
        )


def unseed(apps, schema_editor):
    """Só apaga plano que ninguém assinou: assinatura aponta para plano com PROTECT."""
    Plan = apps.get_model("billing", "Plan")
    Plan.objects.filter(code__in=[p[0] for p in PLANS], subscription__isnull=True).delete()


class Migration(migrations.Migration):
    dependencies = [("billing", "0001_initial")]
    operations = [migrations.RunPython(seed, unseed)]
