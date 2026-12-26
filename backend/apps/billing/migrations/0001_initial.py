"""Assinatura das lojas: plano, assinatura e aviso de cobrança."""
import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True
    dependencies = [("tenants", "0001_initial")]
    operations = [
        migrations.CreateModel(
            name="Plan",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("code", models.SlugField(max_length=40, unique=True)),
                ("name", models.CharField(max_length=80)),
                ("price_cents", models.PositiveIntegerField()),
                ("max_participants", models.PositiveIntegerField(blank=True, null=True,
                    help_text="Vazio = sem teto de participantes.")),
                ("active", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={"verbose_name": "Plano", "verbose_name_plural": "Planos",
                     "ordering": ("price_cents",)},
        ),
        migrations.CreateModel(
            name="Subscription",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("provider", models.CharField(choices=[("nuvemshop", "Fatura da Nuvemshop"),
                    ("mercadopago", "Assinatura Mercado Pago"),
                    ("manual", "Conferido à mão (Pix/boleto)")], default="manual", max_length=16)),
                ("state", models.CharField(choices=[("trialing", "Em teste"), ("active", "Em dia"),
                    ("past_due", "Em atraso"), ("canceled", "Cancelada")],
                    default="trialing", max_length=10)),
                ("trial_ends_at", models.DateTimeField(blank=True, null=True)),
                ("current_period_end", models.DateTimeField(blank=True, null=True)),
                ("grace_days", models.PositiveSmallIntegerField(default=5)),
                ("external_reference", models.CharField(blank=True, default="", max_length=120)),
                ("canceled_at", models.DateTimeField(blank=True, null=True)),
                ("note", models.CharField(blank=True, default="", max_length=200)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("plan", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                    related_name="subscriptions", to="billing.plan")),
                ("tenant", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE,
                    related_name="subscription", to="tenants.tenant")),
            ],
            options={"verbose_name": "Assinatura", "verbose_name_plural": "Assinaturas"},
        ),
        migrations.CreateModel(
            name="BillingEvent",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("provider", models.CharField(choices=[("nuvemshop", "Fatura da Nuvemshop"),
                    ("mercadopago", "Assinatura Mercado Pago"),
                    ("manual", "Conferido à mão (Pix/boleto)")], max_length=16)),
                ("external_id", models.CharField(max_length=120)),
                ("kind", models.CharField(max_length=40)),
                ("state_before", models.CharField(blank=True, default="", max_length=10)),
                ("state_after", models.CharField(blank=True, default="", max_length=10)),
                ("received_at", models.DateTimeField(auto_now_add=True)),
                ("processed_at", models.DateTimeField(blank=True, null=True)),
                ("subscription", models.ForeignKey(blank=True, null=True,
                    on_delete=django.db.models.deletion.SET_NULL, related_name="events",
                    to="billing.subscription")),
            ],
            options={"verbose_name": "Aviso de cobrança", "verbose_name_plural": "Avisos de cobrança",
                     "ordering": ("-received_at",)},
        ),
        migrations.AddConstraint(
            model_name="subscription",
            constraint=models.UniqueConstraint(
                condition=models.Q(("external_reference", ""), _negated=True),
                fields=("provider", "external_reference"),
                name="billing_provider_reference_unique"),
        ),
        migrations.AddConstraint(
            model_name="billingevent",
            constraint=models.UniqueConstraint(fields=("provider", "external_id"),
                                               name="billing_event_unique"),
        ),
    ]
