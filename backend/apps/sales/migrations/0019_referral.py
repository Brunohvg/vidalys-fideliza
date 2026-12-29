"""Indicação: regra da loja, código por participante e o par indicou/veio."""
import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("sales", "0018_club_tier"),
        ("participants", "0011_participant_removal"),
        ("tenants", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ReferralProgram",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True,
                                        serialize=False)),
                ("active", models.BooleanField(default=False)),
                ("referrer_points", models.PositiveIntegerField(default=200)),
                ("friend_points", models.PositiveIntegerField(default=200)),
                ("minimum_purchase_cents", models.PositiveBigIntegerField(default=5000)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("tenant", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE,
                                                related_name="referral_program",
                                                to="tenants.tenant")),
                ("updated_by", models.ForeignKey(blank=True, null=True,
                                                 on_delete=django.db.models.deletion.SET_NULL,
                                                 related_name="+",
                                                 to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.CreateModel(
            name="ReferralCode",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True,
                                        serialize=False)),
                ("code", models.CharField(max_length=16)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("participant", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE,
                                                     related_name="referral_code",
                                                     to="participants.programparticipant")),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                             related_name="referral_codes",
                                             to="tenants.tenant")),
            ],
        ),
        migrations.CreateModel(
            name="Referral",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True,
                                        serialize=False)),
                ("status", models.CharField(choices=[("pending", "Aguardando a primeira compra"),
                                                     ("settled", "Paga"),
                                                     ("blocked", "Não vale")],
                                            default="pending", max_length=10)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("settled_at", models.DateTimeField(blank=True, null=True)),
                ("referrer_points", models.PositiveIntegerField(default=0)),
                ("friend_points", models.PositiveIntegerField(default=0)),
                ("friend", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                             related_name="referral_received",
                                             to="participants.programparticipant")),
                ("referrer", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                               related_name="referrals_made",
                                               to="participants.programparticipant")),
                ("settling_sale", models.ForeignKey(blank=True, null=True,
                                                    on_delete=django.db.models.deletion.SET_NULL,
                                                    related_name="+", to="sales.salerecord")),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                             related_name="referrals", to="tenants.tenant")),
            ],
        ),
        migrations.AddConstraint(
            model_name="referralprogram",
            constraint=models.CheckConstraint(
                condition=models.Q(referrer_points__lte=100000)
                & models.Q(friend_points__lte=100000),
                name="referral_points_within_reason"),
        ),
        migrations.AddConstraint(
            model_name="referralcode",
            constraint=models.UniqueConstraint(fields=("tenant", "code"),
                                               name="referral_code_once_per_store"),
        ),
        migrations.AddIndex(
            model_name="referralcode",
            index=models.Index(fields=["tenant", "code"], name="sales_refco_tenant__9f1a2b_idx"),
        ),
        migrations.AddConstraint(
            model_name="referral",
            constraint=models.UniqueConstraint(fields=("tenant", "friend"),
                                               name="referral_friend_only_once"),
        ),
        migrations.AddConstraint(
            model_name="referral",
            constraint=models.CheckConstraint(
                condition=~models.Q(referrer=models.F("friend")),
                name="referral_needs_two_people"),
        ),
        migrations.AddIndex(
            model_name="referral",
            index=models.Index(fields=["tenant", "referrer", "status"],
                               name="sales_refer_tenant__3c7d4e_idx"),
        ),
    ]
