"""Nível VIP do clube, calculado do histórico que o clube realmente produz."""
import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):

    dependencies = [
        ("sales", "0017_storefront_promo"),
        ("tenants", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ClubTier",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("name", models.CharField(max_length=40)),
                ("minimum_spend_cents", models.PositiveBigIntegerField()),
                ("multiplier_bps", models.PositiveIntegerField(default=10000)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                                             related_name="club_tiers", to="tenants.tenant")),
                ("updated_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                                                 related_name="club_tiers", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["minimum_spend_cents", "id"]},
        ),
        migrations.AddConstraint(
            model_name="clubtier",
            constraint=models.UniqueConstraint(
                fields=("tenant", "minimum_spend_cents"), name="club_tier_threshold_once"
            ),
        ),
        migrations.AddConstraint(
            model_name="clubtier",
            constraint=models.CheckConstraint(
                condition=Q(multiplier_bps__gte=10000, multiplier_bps__lte=30000),
                name="club_tier_multiplier_range",
            ),
        ),
    ]
