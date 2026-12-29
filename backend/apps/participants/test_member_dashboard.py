"""Read-only member dashboard must not create VIP or currency totals."""
from datetime import timedelta

from django.test import TestCase, override_settings
from django.utils import timezone

from django.contrib.auth import get_user_model

from apps.participants.member_portal_views import (
    _member_cashback_snapshot, _member_missions, _member_vip_snapshot,
)
from apps.participants.models import ProgramParticipant
from apps.sales.models import ClubTier, SaleRecord
from apps.tenants.models import Tenant
from apps.wallets.models import CashbackEvent
from apps.wallets.services import append_cashback_event


class ClubReadOnlyDashboardTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(username="clube-readonly-owner")
        self.tenant = Tenant.objects.create(
            name="Loja Fidelidade", slug="clube-readonly", status=Tenant.Status.ACTIVE,
        )
        self.other = Tenant.objects.create(
            name="Outra Loja", slug="clube-readonly-other", status=Tenant.Status.ACTIVE,
        )
        self.participant = ProgramParticipant.objects.create(
            tenant=self.tenant, display_name="Cliente QA", contact_email="cliente@example.com",
            status=ProgramParticipant.Status.ACTIVE,
            consent_at=timezone.now() - timedelta(days=45),
            consent_channel=ProgramParticipant.ConsentChannel.CUSTOMER_PORTAL,
            terms_version="v1",
        )

    def test_missing_rule_and_wallet_are_unavailable_not_fake_zero(self):
        self.assertEqual(_member_vip_snapshot(self.tenant, self.participant), {
            "vip_level": None, "vip_next_level": None, "vip_progress_percent": None,
            "vip_multiplier_bps": None,
        })
        self.assertEqual(_member_cashback_snapshot(self.tenant, self.participant), {
            "cashback_balance_cents": None,
            "cashback_pending_cents": None,
            "cashback_status": "not_active",
        })
        self.assertEqual(_member_missions(self.tenant, self.participant), [])

    def test_tier_reads_store_sales_from_same_tenant_and_rolling_window(self):
        """O nível vem das faixas da loja e do gasto em vendas que contam.

        Antes somava LoyaltyGrant, que o caminho em producao nunca grava: o
        Meu Clube mostrava nível vazio enquanto o balcão ja aplicava
        multiplicador na mesma cliente.
        """
        bronze = ClubTier.objects.create(
            tenant=self.tenant, name="Bronze", minimum_spend_cents=0,
            multiplier_bps=10000, updated_by=self.owner,
        )
        silver = ClubTier.objects.create(
            tenant=self.tenant, name="Prata", minimum_spend_cents=10000,
            multiplier_bps=12000, updated_by=self.owner,
        )
        gold = ClubTier.objects.create(
            tenant=self.tenant, name="Ouro", minimum_spend_cents=20000,
            multiplier_bps=15000, updated_by=self.owner,
        )
        empty = _member_vip_snapshot(self.tenant, self.participant)
        self.assertEqual(empty["vip_level"], bronze.name)
        self.assertEqual(empty["vip_progress_percent"], 0)

        self._sale(12000, days_ago=1)
        current = _member_vip_snapshot(self.tenant, self.participant)
        self.assertEqual(current["vip_level"], silver.name)
        self.assertEqual(current["vip_next_level"], gold.name)
        self.assertEqual(current["vip_progress_percent"], 20)

        # Fora da janela de 365 dias nao promove.
        self._sale(50000, days_ago=400)
        self.assertEqual(_member_vip_snapshot(self.tenant, self.participant)["vip_level"],
                         silver.name)
        # Faixas sao por loja: outra loja nao herda nivel nem gasto.
        self.assertIsNone(_member_vip_snapshot(self.other, self.participant)["vip_level"])

    def test_level_without_entry_tier_still_appears_for_who_reached_it(self):
        """Loja que criou só "Ouro a partir de R$ 500" não some do Meu Clube.

        Exigíamos faixa de entrada em zero para mostrar qualquer coisa. O
        balcão já dava o multiplicador a quem passou do mínimo, e a cliente
        não via nível nenhum — nem sabia que era Ouro.
        """
        ClubTier.objects.create(
            tenant=self.tenant, name="Ouro", minimum_spend_cents=50000,
            multiplier_bps=15000, updated_by=self.owner,
        )
        # Ainda não alcançou: sem nível, mas com o caminho até ele.
        self._sale(25000, days_ago=1)
        on_the_way = _member_vip_snapshot(self.tenant, self.participant)
        self.assertIsNone(on_the_way["vip_level"])
        self.assertEqual(on_the_way["vip_next_level"], "Ouro")
        self.assertEqual(on_the_way["vip_progress_percent"], 50)

        # Alcançou: o nível aparece, mesmo sem degrau em zero.
        self._sale(30000, days_ago=1)
        reached = _member_vip_snapshot(self.tenant, self.participant)
        self.assertEqual(reached["vip_level"], "Ouro")
        self.assertIsNone(reached["vip_next_level"])
        self.assertEqual(reached["vip_progress_percent"], 100)

    def test_snapshot_carries_the_multiplier_she_actually_gets(self):
        """A tela de Regras dizia "ganhe 2%" para quem ganha 3%.

        O nível multiplica a taxa da loja, e o app não tinha como saber o
        multiplicador dela: o snapshot não mandava esse número.
        """
        ClubTier.objects.create(
            tenant=self.tenant, name="Ouro", minimum_spend_cents=50000,
            multiplier_bps=15000, updated_by=self.owner,
        )
        self._sale(60000, days_ago=1)
        snapshot = _member_vip_snapshot(self.tenant, self.participant)
        self.assertEqual(snapshot["vip_level"], "Ouro")
        self.assertEqual(snapshot["vip_multiplier_bps"], 15000)

    def test_who_has_no_level_gets_no_multiplier(self):
        """Sem nível, a taxa é a da loja: mandar 10000 sugeriria um nível."""
        ClubTier.objects.create(
            tenant=self.tenant, name="Ouro", minimum_spend_cents=50000,
            multiplier_bps=15000, updated_by=self.owner,
        )
        self.assertIsNone(
            _member_vip_snapshot(self.tenant, self.participant)["vip_multiplier_bps"])

    def test_no_tier_at_all_shows_nothing(self):
        """Sem faixa cadastrada não há nível nem promessa de nível."""
        self.assertEqual(_member_vip_snapshot(self.tenant, self.participant), {
            "vip_level": None, "vip_next_level": None, "vip_progress_percent": None,
            "vip_multiplier_bps": None,
        })

    def _sale(self, cents, *, days_ago):
        when = timezone.now() - timedelta(days=days_ago)
        self._seq = getattr(self, "_seq", 0) + 1
        return SaleRecord.objects.create(
            tenant=self.tenant, participant=self.participant, channel="counter",
            external_reference=f"VIP-READONLY-{self._seq:03d}",
            eligible_amount_cents=cents, reported_total_cents=cents,
            order_status="paid", reported_paid_at=when,
            state=SaleRecord.State.VERIFIED_MANUAL,
        )

    @override_settings(FIDELIZA_LEDGER_WRITES_ENABLED=True)
    def test_cashback_is_derived_only_from_immutable_ledger(self):
        append_cashback_event(
            participant=self.participant, kind=CashbackEvent.Kind.ACCRUAL,
            amount_cents=345, idempotency_key="snapshot:accrual",
            rule_version="v1", source_order_id="VIP-100",
        )
        pending = _member_cashback_snapshot(self.tenant, self.participant)
        self.assertEqual(pending["cashback_pending_cents"], 345)
        self.assertEqual(pending["cashback_balance_cents"], 0)
        append_cashback_event(
            participant=self.participant, kind=CashbackEvent.Kind.RELEASE,
            amount_cents=345, idempotency_key="snapshot:release",
            rule_version="v1", source_order_id="VIP-100",
        )
        result = _member_cashback_snapshot(self.tenant, self.participant)
        self.assertEqual(result["cashback_balance_cents"], 345)
        self.assertEqual(result["cashback_pending_cents"], 0)
        self.assertEqual(result["cashback_status"], "ledger_only")
        self.assertIsNone(_member_cashback_snapshot(self.other, self.participant)["cashback_balance_cents"])
