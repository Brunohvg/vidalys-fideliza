"""Nível VIP do clube: janela de gasto, multiplicador e respeito ao teto.

O risco aqui é o nível virar uma porta que fura o teto por venda e o
orçamento. Os testes fixam que ele entra ANTES do teto e nunca depois.
"""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.participants.models import ProgramParticipant
from apps.tenants.models import Tenant
from .club_tiers import ladder, multiplier_bps, rolling_spend_cents, tier_for
from .models import ClubTier, CounterPilot, PointRuleDraft, SaleRecord
from .pilot import points_for


@override_settings(SECURE_SSL_REDIRECT=False)
class ClubTierTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.owner = User.objects.create_user(username="tier-owner")
        self.tenant = Tenant.objects.create(name="Loja Nivel", slug="tier-qa",
                                            platform="independent", status=Tenant.Status.ACTIVE)
        joined = timezone.now() - timedelta(days=400)
        self.ana = ProgramParticipant.objects.create(
            tenant=self.tenant, display_name="Ana", contact_email="ana@example.invalid",
            external_customer_id=None, consent_at=joined,
            consent_channel=ProgramParticipant.ConsentChannel.CUSTOMER_PORTAL,
            terms_version="v1", status=ProgramParticipant.Status.ACTIVE,
        )
        ProgramParticipant.objects.filter(pk=self.ana.pk).update(joined_at=joined)
        # 2 pontos por real.
        PointRuleDraft.objects.create(tenant=self.tenant, points=2, per_cents=100, hold_days=0,
                                      validity_days=365, updated_by=self.owner)
        CounterPilot.objects.create(tenant=self.tenant, active=True, per_sale_cap_points=1_000_000,
                                    budget_points=10_000_000, updated_by=self.owner)
        self.seq = 0

    def _sale(self, cents, *, days_ago=1, state=SaleRecord.State.VERIFIED_MANUAL, **extra):
        self.seq += 1
        when = timezone.now() - timedelta(days=days_ago)
        return SaleRecord.objects.create(
            tenant=self.tenant, participant=self.ana, channel=SaleRecord.Channel.COUNTER,
            external_reference=f"V{self.seq:05d}", evidence_reference=f"C{self.seq:05d}",
            eligible_amount_cents=cents, reported_paid_at=when, state=state, **extra,
        )

    def _tier(self, name, minimum, bps):
        return ClubTier.objects.create(tenant=self.tenant, name=name,
                                       minimum_spend_cents=minimum, multiplier_bps=bps,
                                       updated_by=self.owner)

    # ---------- janela de gasto ----------

    def test_spend_counts_only_the_last_365_days(self):
        self._sale(10_000, days_ago=10)
        self._sale(50_000, days_ago=400)          # fora da janela
        self.assertEqual(rolling_spend_cents(self.tenant.pk, self.ana.pk), 10_000)

    def test_rejected_and_refunded_sales_do_not_count(self):
        self._sale(10_000)
        self._sale(90_000, state=SaleRecord.State.REJECTED)
        self._sale(80_000, order_status=SaleRecord.OrderStatus.REFUNDED)
        self.assertEqual(rolling_spend_cents(self.tenant.pk, self.ana.pk), 10_000)

    # ---------- escolha do nível ----------

    def test_without_tiers_the_rate_is_untouched(self):
        self._sale(100_000)
        self.assertIsNone(tier_for(self.tenant.pk, self.ana.pk))
        self.assertEqual(multiplier_bps(self.tenant.pk, self.ana.pk), 10_000)
        self.assertEqual(points_for(self.tenant.pk, 10_000, participant_id=self.ana.pk)[0], 200)

    def test_highest_reached_tier_wins(self):
        self._tier("Prata", 0, 10_000)
        self._tier("Ouro", 50_000, 15_000)
        self._tier("Diamante", 200_000, 20_000)
        self._sale(60_000)
        self.assertEqual(tier_for(self.tenant.pk, self.ana.pk).name, "Ouro")
        self.assertEqual(multiplier_bps(self.tenant.pk, self.ana.pk), 15_000)

    def test_below_every_threshold_means_no_tier_and_normal_rate(self):
        self._tier("Ouro", 50_000, 15_000)        # sem faixa de entrada
        self._sale(1_000)
        self.assertIsNone(tier_for(self.tenant.pk, self.ana.pk))
        self.assertEqual(points_for(self.tenant.pk, 10_000, participant_id=self.ana.pk)[0], 200)

    # ---------- o que não pode cair ----------

    def test_multiplier_applies_before_the_per_sale_cap(self):
        """Nível aumenta a taxa; o teto por venda continua sendo a última palavra."""
        self._tier("Ouro", 0, 20_000)             # 2x
        self._sale(100_000)
        semteto = points_for(self.tenant.pk, 10_000, participant_id=self.ana.pk)
        self.assertEqual(semteto, (400, False))   # 200 normais × 2

        CounterPilot.objects.filter(tenant=self.tenant).update(per_sale_cap_points=250)
        comteto, capped = points_for(self.tenant.pk, 10_000, participant_id=self.ana.pk)
        self.assertEqual(comteto, 250)
        self.assertTrue(capped)

    def test_anonymous_quote_has_no_tier(self):
        """A vitrine fala com quem ainda não é cliente: taxa normal, sem prometer nível."""
        self._tier("Ouro", 0, 20_000)
        self.assertEqual(points_for(self.tenant.pk, 10_000)[0], 200)

    # ---------- escada para a tela ----------

    def test_ladder_reports_where_she_is_and_what_is_missing(self):
        self._tier("Prata", 0, 10_000)
        self._tier("Ouro", 50_000, 15_000)
        self._sale(20_000)
        data = ladder(self.tenant.pk, self.ana.pk)
        self.assertEqual([t["name"] for t in data["tiers"]], ["Prata", "Ouro"])
        self.assertEqual(data["spent_cents"], 20_000)
        self.assertEqual(data["next"], {"name": "Ouro", "missing_cents": 30_000})

    def test_ladder_without_tiers_is_empty_not_an_error(self):
        self.assertEqual(ladder(self.tenant.pk, self.ana.pk),
                         {"tiers": [], "current": None, "spent_cents": 0, "next": None})
