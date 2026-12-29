"""Indicação: a cliente traz uma amiga, as duas ganham.

O risco desta funcionalidade é inteiro de fraude: cadastro é grátis de
fabricar. Por isso o pagamento acontece na primeira COMPRA da indicada, e os
testes aqui existem para que essa escolha não seja desfeita sem querer.
"""
import hashlib
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.participants.models import ProgramParticipant
from apps.points.models import PointLot
from apps.tenants.models import Tenant, TenantMembership
from . import referral
from .models import CounterPilot, PointRuleDraft, Referral, ReferralProgram, SaleRecord
from .pilot import source_reference

FLAGS = {"FIDELIZA_LEDGER_WRITES_ENABLED": True, "FIDELIZA_POINTS_WRITES_ENABLED": True}


@override_settings(SECURE_SSL_REDIRECT=False, **FLAGS)
class ReferralTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.owner = User.objects.create_user(username="ind-owner")
        self.tenant = Tenant.objects.create(name="Loja Indicação", slug="ind-qa",
                                            platform="independent", status=Tenant.Status.ACTIVE)
        TenantMembership.objects.create(user=self.owner, tenant=self.tenant,
                                        role=TenantMembership.Role.OWNER)
        PointRuleDraft.objects.create(tenant=self.tenant, points=2, per_cents=100, hold_days=0,
                                      validity_days=365, updated_by=self.owner)
        self.pilot = CounterPilot.objects.create(
            tenant=self.tenant, active=True, counter_enabled=True, per_sale_cap_points=5_000,
            budget_points=100_000, updated_by=self.owner)
        self.program = ReferralProgram.objects.create(
            tenant=self.tenant, active=True, referrer_points=200, friend_points=150,
            minimum_purchase_cents=5_000, updated_by=self.owner)
        self.ana = self._member("Ana")
        self.bia = self._member("Bia")

    def _member(self, name):
        joined = timezone.now() - timedelta(days=40)
        person = ProgramParticipant.objects.create(
            tenant=self.tenant, display_name=name,
            contact_email=f"{name.lower()}@example.invalid", consent_at=joined,
            consent_channel=ProgramParticipant.ConsentChannel.CUSTOMER_PORTAL,
            terms_version="v1", status=ProgramParticipant.Status.ACTIVE)
        ProgramParticipant.objects.filter(pk=person.pk).update(joined_at=joined)
        return ProgramParticipant.objects.get(pk=person.pk)

    def _invite(self, referrer=None, friend=None):
        code = referral.code_for(referrer or self.ana).code
        return referral.register(tenant_id=self.tenant.id, code=code, friend=friend or self.bia)

    def _buy(self, participant, cents):
        """Venda de balcão creditada pelo caminho real, incluindo a liquidação."""
        self._seq = getattr(self, "_seq", 0) + 1
        sale = SaleRecord.objects.create(
            tenant=self.tenant, participant=participant, channel="counter",
            external_reference=f"IND-QA-{self._seq:03d}",
            eligible_amount_cents=cents, reported_total_cents=cents,
            order_status="paid", reported_paid_at=timezone.now(),
            state=SaleRecord.State.VERIFIED_MANUAL)
        from .pilot import grant_for_review
        return sale, grant_for_review(sale, self.owner)

    def _buy_online(self, participant, cents):
        """Compra no site: credita direto no ledger, sem SaleRecord nenhum.

        É assim que o caminho da Nuvemshop funciona de verdade, e é por isso
        que olhar só SaleRecord não bastava para saber se ela já era cliente.
        """
        from apps.points.services import create_pending_lot
        self._seq = getattr(self, "_seq", 0) + 1
        agora = timezone.now()
        ref = f"site:{self._seq:03d}"
        create_pending_lot(
            participant=participant, channel="nuvemshop", source_reference=ref,
            eligible_amount_cents=cents, points=max(cents // 100, 1), rule_version="v1-teste",
            paid_at=agora, unlock_at=agora, expires_at=agora + timedelta(days=365),
            verification_digest=hashlib.sha256(ref.encode()).hexdigest())
        return ref

    def _balance(self, participant):
        return sum(PointLot.objects.filter(
            tenant=self.tenant, channel=referral.CHANNEL,
            wallet__participant=participant).values_list("points_issued", flat=True))

    # ---------- o código ----------

    def test_code_is_stable_and_says_nothing_about_who_owns_it(self):
        first = referral.code_for(self.ana)
        self.assertEqual(referral.code_for(self.ana).pk, first.pk)
        self.assertNotIn(str(self.ana.pk)[:8], first.code)
        self.assertNotIn("ANA", first.code.upper())
        self.assertEqual(referral.referrer_for(self.tenant.id, first.code).pk, self.ana.pk)

    def test_code_of_another_store_does_not_work_here(self):
        other = Tenant.objects.create(name="Outra", slug="ind-outra", platform="independent",
                                      status=Tenant.Status.ACTIVE)
        code = referral.code_for(self.ana).code
        self.assertIsNone(referral.referrer_for(other.id, code))

    # ---------- o convite ----------

    def test_nobody_refers_themselves(self):
        code = referral.code_for(self.ana).code
        self.assertIsNone(referral.register(tenant_id=self.tenant.id, code=code, friend=self.ana))

    def test_who_already_bought_here_is_not_a_referral(self):
        """Cliente da casa não é indicada. Senão a indicação vira desconto retroativo."""
        self._buy(self.bia, 10_000)
        self.assertIsNone(self._invite())

    def test_who_only_ever_bought_online_is_not_a_referral_either(self):
        """A cliente do site também é cliente da casa.

        O site credita sem SaleRecord, então a checagem antiga não a via: uma
        cliente que comprava no site havia meses podia digitar um convite e a
        loja pagava os dois lados por quem ela já tinha.
        """
        self._buy_online(self.bia, 10_000)
        self.assertIsNone(self._invite())

    def test_a_bonus_does_not_make_someone_a_customer(self):
        """Crédito de campanha não é compra: quem só ganhou bônus ainda pode ser indicada."""
        from apps.points.services import create_pending_lot
        agora = timezone.now()
        create_pending_lot(
            participant=self.bia, channel="campaign", source_reference="camp:bem-vinda",
            eligible_amount_cents=0, points=100, rule_version="v1-teste", paid_at=agora,
            unlock_at=agora, expires_at=agora + timedelta(days=90),
            verification_digest=hashlib.sha256(b"camp:bem-vinda").hexdigest())
        self.assertIsNotNone(self._invite())

    def test_a_friend_is_only_referred_once(self):
        self.assertIsNotNone(self._invite())
        cris = self._member("Cris")
        self.assertIsNone(self._invite(referrer=cris, friend=self.bia))
        self.assertEqual(Referral.objects.filter(tenant=self.tenant, friend=self.bia).count(), 1)

    def test_invalid_code_does_not_explode(self):
        """Código errado no cadastro não pode impedir a pessoa de entrar no clube."""
        self.assertIsNone(referral.register(tenant_id=self.tenant.id, code="XXXXXXXX",
                                            friend=self.bia))
        self.assertIsNone(referral.register(tenant_id=self.tenant.id, code="", friend=self.bia))
        self.assertIsNone(referral.register(tenant_id=self.tenant.id, code=None, friend=self.bia))

    def test_program_off_registers_nothing(self):
        self.program.active = False
        self.program.save(update_fields=["active"])
        self.assertIsNone(self._invite())

    # ---------- o pagamento ----------

    def test_first_purchase_pays_both_sides(self):
        self._invite()
        self._buy(self.bia, 10_000)

        self.assertEqual(self._balance(self.ana), 200)
        self.assertEqual(self._balance(self.bia), 150)
        settled = Referral.objects.get(tenant=self.tenant, friend=self.bia)
        self.assertEqual(settled.status, Referral.Status.SETTLED)
        self.assertEqual((settled.referrer_points, settled.friend_points), (200, 150))
        self.assertIsNotNone(settled.settled_at)

    def test_purchase_below_the_minimum_does_not_settle(self):
        """Uma venda de R$ 1 no balcão não pode virar moeda de troca."""
        self._invite()
        self._buy(self.bia, 1_000)
        self.assertEqual(self._balance(self.ana), 0)
        self.assertEqual(Referral.objects.get(friend=self.bia).status, Referral.Status.PENDING)

    def test_second_purchase_does_not_pay_again(self):
        self._invite()
        self._buy(self.bia, 10_000)
        self._buy(self.bia, 20_000)
        self.assertEqual(self._balance(self.ana), 200)
        self.assertEqual(self._balance(self.bia), 150)

    def test_bonus_lot_records_no_purchase_value(self):
        """O bônus não tem compra própria: somar a compra da amiga contaria a
        mesma venda duas vezes no faturamento."""
        self._invite()
        self._buy(self.bia, 10_000)
        lots = PointLot.objects.filter(tenant=self.tenant, channel=referral.CHANNEL)
        self.assertEqual(lots.count(), 2)
        self.assertTrue(all(lot.eligible_amount_cents == 0 for lot in lots))

    def test_budget_pays_both_or_neither(self):
        """Metade de uma indicação é pior que esperar: uma vê a amiga receber."""
        CounterPilot.objects.filter(pk=self.pilot.pk).update(budget_points=100)
        self._invite()
        self._buy(self.bia, 10_000)
        self.assertEqual(self._balance(self.ana), 0)
        self.assertEqual(self._balance(self.bia), 0)
        self.assertEqual(Referral.objects.get(friend=self.bia).status, Referral.Status.PENDING)

    def test_paused_club_does_not_settle(self):
        self._invite()
        CounterPilot.objects.filter(pk=self.pilot.pk).update(active=False)
        self._buy(self.bia, 10_000)
        self.assertEqual(self._balance(self.ana), 0)

    def test_referrer_who_left_the_club_blocks_the_referral(self):
        self._invite()
        ProgramParticipant.objects.filter(pk=self.ana.pk).update(
            status=ProgramParticipant.Status.WITHDRAWN)
        self._buy(self.bia, 10_000)
        self.assertEqual(self._balance(self.bia), 0)
        self.assertEqual(Referral.objects.get(friend=self.bia).status, Referral.Status.BLOCKED)

    def test_a_purchase_that_generated_no_points_does_not_settle(self):
        """Compra anterior à adesão não paga a cliente, então não paga a indicação."""
        self._invite()
        old = timezone.now() - timedelta(days=90)
        sale = SaleRecord.objects.create(
            tenant=self.tenant, participant=self.bia, channel="counter",
            external_reference="IND-QA-OLD", eligible_amount_cents=10_000,
            reported_total_cents=10_000, order_status="paid", reported_paid_at=old,
            state=SaleRecord.State.VERIFIED_MANUAL)
        from .pilot import grant_for_review
        points, reason = grant_for_review(sale, self.owner)
        self.assertEqual((points, reason), (0, "before_join"))
        self.assertFalse(PointLot.objects.filter(
            tenant=self.tenant, source_reference=source_reference(sale)).exists())
        self.assertEqual(self._balance(self.ana), 0)

    # ---------- o resumo ----------

    def test_summary_counts_only_what_was_really_paid(self):
        self._invite()
        cris = self._member("Cris")
        self._invite(friend=cris)
        self._buy(self.bia, 10_000)

        summary = referral.summary_for(self.ana)
        self.assertEqual(summary, {"invited": 2, "settled": 1, "points_earned": 200})
