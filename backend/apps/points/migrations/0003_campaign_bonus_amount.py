"""Bônus de campanha grava valor 0: não há compra por trás dele.

A trava antiga exigia valor > 0 em todo lote, o que é certo para crédito
vindo de venda e impossível para bônus. A nova mantém a exigência onde ela
protege e abre exceção só no canal "campaign".
"""
from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):

    dependencies = [
        ("points", "0002_immutable_postgres_ledger"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="pointlot",
            name="point_lot_positive_amount",
        ),
        migrations.AddConstraint(
            model_name="pointlot",
            constraint=models.CheckConstraint(
                condition=Q(eligible_amount_cents__gt=0) | Q(channel="campaign"),
                name="point_lot_amount_matches_origin",
            ),
        ),
    ]
