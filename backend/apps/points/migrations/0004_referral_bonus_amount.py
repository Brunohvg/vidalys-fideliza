"""Bônus de indicação grava valor 0, pela mesma razão do bônus de campanha.

Indicação não tem compra própria por trás: a compra que a fecha é da
indicada e já gerou o lote dela. Inventar um valor aqui sujaria o ledger com
uma venda que não existiu, e somar o valor da compra da amiga no lote de quem
indicou seria pior ainda - contaria a mesma venda duas vezes no faturamento.
"""
from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):

    dependencies = [
        ("points", "0003_campaign_bonus_amount"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="pointlot",
            name="point_lot_amount_matches_origin",
        ),
        migrations.AddConstraint(
            model_name="pointlot",
            constraint=models.CheckConstraint(
                condition=Q(eligible_amount_cents__gt=0)
                | Q(channel__in=["campaign", "referral"]),
                name="point_lot_amount_matches_origin",
            ),
        ),
    ]
