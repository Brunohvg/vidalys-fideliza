import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("tenants", "0001_initial"),
        ("billing", "0004_plan_mercadopago_price"),
    ]

    operations = [
        migrations.CreateModel(
            name="SubscriptionIntent",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False,
                                        primary_key=True, serialize=False)),
                ("payer_email", models.EmailField(max_length=254)),
                ("status", models.CharField(
                    choices=[("open", "Aguardando o lojista concluir"),
                             ("matched", "Casada com a assinatura"),
                             ("expired", "Expirou sem conclusão")],
                    default="open", max_length=10)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("matched_at", models.DateTimeField(blank=True, null=True)),
                ("preapproval_id", models.CharField(blank=True, default="", max_length=60)),
                ("plan", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                                           related_name="intents", to="billing.plan")),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                             related_name="subscription_intents",
                                             to="tenants.tenant")),
            ],
            options={"ordering": ["-created_at"]},
        ),
        migrations.AddIndex(
            model_name="subscriptionintent",
            index=models.Index(fields=["payer_email", "plan", "status"],
                               name="billing_sub_payer_e_83674e_idx"),
        ),
    ]
