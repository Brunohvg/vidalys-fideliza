"""Instalação pela loja de aplicativos: a loja nasce em rascunho e espera dono."""
import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("nuvemshop", "0012_order_event_backfill_topic"),
        ("tenants", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="NuvemshopInstallClaim",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("store_id", models.CharField(max_length=64)),
                ("token_digest", models.CharField(max_length=64, unique=True)),
                ("expires_at", models.DateTimeField()),
                ("claimed_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("claimed_by", models.ForeignKey(blank=True, null=True,
                    on_delete=django.db.models.deletion.SET_NULL,
                    related_name="+", to=settings.AUTH_USER_MODEL)),
                ("tenant", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE,
                    related_name="nuvemshop_install_claim", to="tenants.tenant")),
            ],
            options={"indexes": [models.Index(fields=["expires_at"], name="nuv_claim_exp_idx")]},
        ),
    ]
