"""Nível VIP passa a ter uma definição só: sales.ClubTier.

LoyaltyTier era alimentado por LoyaltyGrant, que o caminho em produção nunca
grava, então ele nunca se movia. Mantê-lo ao lado do ClubTier deixaria duas
respostas para "que nível esta cliente tem" — e elas divergiriam no dia em
que o caminho com prova de PSP fosse ligado.

MemberTierSnapshot passa a apontar para o nível único. A tabela de snapshots
é derivada (recalculada a cada concessão) e o caminho que a escreve está
desligado por flag, então não há histórico a preservar na troca.
"""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("loyalty", "0006_verified_psp_fee_receipts"),
        ("sales", "0018_club_tier"),
    ]

    operations = [
        migrations.RunSQL(
            # Derivado e sem escrita ativa: esvaziar evita FK órfã na troca.
            "DELETE FROM loyalty_membertiersnapshot;",
            reverse_sql=migrations.RunSQL.noop,
        ),
        migrations.AlterField(
            model_name="membertiersnapshot",
            name="tier",
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                                    to="sales.clubtier"),
        ),
        migrations.DeleteModel(name="LoyaltyTier"),
    ]
