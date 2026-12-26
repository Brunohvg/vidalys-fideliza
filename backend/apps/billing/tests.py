"""Assinatura: o que ela bloqueia e, sobretudo, o que ela nunca bloqueia."""
from datetime import timedelta

from django.test import TestCase, override_settings
from django.utils import timezone

from apps.points.models import PointEvent, PointWallet
from apps.points.services import lot_balances, transition_points
from apps.sales.models import CounterPilot
from apps.sales.pilot import can_grant, release_due
from apps.sales.policy import blockers, can_operate, ledger_write_allowed
from apps.sales.test_online_redemption import FLAGS, StoreFixture
from .access import effective_state, grants_allowed, over_plan_limit, snapshot
from .models import BillingEvent, Plan, Subscription


@override_settings(**FLAGS)
class SubscriptionAccessTests(StoreFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.plan = Plan.objects.create(code="clube-500", name="Clube 500",
                                        price_cents=7900, max_participants=500)

        self.pilot = CounterPilot.objects.get(tenant=self.tenant)

    def subscribe(self, **kwargs):
        return Subscription.objects.create(tenant=self.tenant, plan=self.plan, **kwargs)

    def balances(self):
        total = {"pending": 0, "available": 0, "reserved": 0}
        wallet = PointWallet.objects.filter(participant=self.ana).first()
        for lot in (wallet.lots.all() if wallet else []):
            for bucket, value in lot_balances(lot).items():
                total[bucket] += value
        return total

    def wallet(self):
        return PointWallet.objects.get(participant=self.ana)

    # ---------- estado de verdade ----------

    def test_trial_in_force_allows_granting(self):
        self.subscribe(state=Subscription.State.TRIALING,
                       trial_ends_at=timezone.now() + timedelta(days=3))
        self.assertTrue(grants_allowed(self.tenant))
        self.assertTrue(can_grant(self.tenant))

    def test_expired_trial_counts_as_late_even_without_webhook(self):
        sub = self.subscribe(state=Subscription.State.TRIALING,
                             trial_ends_at=timezone.now() - timedelta(minutes=1))
        self.assertEqual(effective_state(sub), Subscription.State.PAST_DUE)
        self.assertFalse(grants_allowed(self.tenant))

    def test_paid_period_respects_the_grace_days(self):
        sub = self.subscribe(state=Subscription.State.ACTIVE, grace_days=5,
                             current_period_end=timezone.now() - timedelta(days=4))
        self.assertEqual(effective_state(sub), Subscription.State.ACTIVE)   # ainda na tolerância
        sub.current_period_end = timezone.now() - timedelta(days=6)
        self.assertEqual(effective_state(sub), Subscription.State.PAST_DUE)

    def test_store_without_subscription_keeps_working(self):
        # Quem ainda não assinou é contido pelo modo TESTE, não pela cobrança.
        self.assertTrue(grants_allowed(self.tenant))
        self.assertEqual(snapshot(self.tenant)["state"], None)

    # ---------- o que atrasar bloqueia ----------

    def test_late_store_stops_granting_and_says_why(self):
        self.subscribe(state=Subscription.State.PAST_DUE)
        self.assertFalse(can_grant(self.tenant))
        self.assertIn("Assinatura em atraso", blockers(self.pilot)[0])
        # O clube em si não é pausado: portal, avisos e liberação seguem.
        self.assertTrue(can_operate(self.tenant))

    def test_canceled_store_stops_granting(self):
        self.subscribe(state=Subscription.State.CANCELED, canceled_at=timezone.now())
        self.assertFalse(can_grant(self.tenant))
        self.assertIn("cancelada", blockers(self.pilot)[0].lower())

    def test_site_order_of_a_late_store_grants_nothing(self):
        self.paid("9001", 20000)
        self.assertEqual(self.balances()["pending"] + self.balances()["available"], 2000)
        self.subscribe(state=Subscription.State.PAST_DUE)
        self.paid("9002", 50000)                                   # compra nova, loja em atraso
        self.assertEqual(self.balances()["pending"] + self.balances()["available"], 2000)

    # ---------- o que atrasar NUNCA bloqueia ----------

    def test_customer_can_still_spend_what_she_already_has(self):
        self.paid("9003", 20000)
        release_due(self.wallet())
        self.subscribe(state=Subscription.State.PAST_DUE)
        lot = self.wallet().lots.first()
        transition_points(lot_id=lot.pk, kind=PointEvent.Kind.RESERVE, amount=500,
                          idempotency_key="reserva-atraso")
        transition_points(lot_id=lot.pk, kind=PointEvent.Kind.REDEEM, amount=500,
                          idempotency_key="resgate-atraso", external_receipt="teste:atraso")
        self.assertEqual(self.balances()["available"], 1500)        # usou os R$ 5

    def test_the_ledger_never_closes_for_the_customer(self):
        # Em QUALQUER estado da assinatura, inclusive cancelada: baixa e reserva
        # seguem. Reservar é o primeiro passo de usar o saldo, não é crédito novo.
        for state in Subscription.State:
            Subscription.objects.filter(tenant=self.tenant).delete()
            self.subscribe(state=state, canceled_at=timezone.now())
            self.assertTrue(ledger_write_allowed(self.tenant, settles=True), state)
            self.assertTrue(ledger_write_allowed(self.tenant, settles=False), state)
            self.assertEqual(can_grant(self.tenant),
                             state in (Subscription.State.TRIALING, Subscription.State.ACTIVE), state)

    def test_pending_credit_of_a_late_store_still_releases(self):
        from apps.sales.models import ProgramMode
        ProgramMode.objects.filter(tenant=self.tenant).update(giftback_hold_days=0)
        self.paid("9005", 20000)
        self.subscribe(state=Subscription.State.PAST_DUE)
        release_due(self.wallet())
        self.assertEqual(self.balances()["available"], 2000)      # o que já foi ganho vai até o fim

    def test_member_portal_keeps_answering_a_late_store(self):
        self.paid("9004", 20000)
        self.subscribe(state=Subscription.State.CANCELED, canceled_at=timezone.now())
        out = self.client.get(f"/api/v1/public/clubs/{self.tenant.slug}/")
        self.assertEqual(out.status_code, 200)                      # a cliente não vê a cobrança

    # ---------- teto do plano é aviso, não bloqueio ----------

    def test_over_plan_limit_warns_without_blocking(self):
        Plan.objects.filter(pk=self.plan.pk).update(max_participants=0)
        self.subscribe(state=Subscription.State.ACTIVE)
        over = over_plan_limit(self.tenant)
        self.assertEqual((over["limit"], over["over"]), (0, over["active"]))
        self.assertTrue(can_grant(self.tenant))                     # crescer não pune a loja

    def test_plan_without_limit_never_warns(self):
        Plan.objects.filter(pk=self.plan.pk).update(max_participants=None)
        self.subscribe(state=Subscription.State.ACTIVE)
        self.assertIsNone(over_plan_limit(self.tenant))


class BillingEventTests(TestCase):
    def test_the_same_notice_is_stored_once(self):
        from django.db import IntegrityError, transaction
        BillingEvent.objects.create(provider=Subscription.Provider.MERCADOPAGO,
                                    external_id="preapproval-1", kind="authorized_payment")
        with self.assertRaises(IntegrityError), transaction.atomic():
            BillingEvent.objects.create(provider=Subscription.Provider.MERCADOPAGO,
                                        external_id="preapproval-1", kind="authorized_payment")
        self.assertEqual(BillingEvent.objects.count(), 1)

    def test_same_id_from_another_provider_is_a_different_notice(self):
        for provider in (Subscription.Provider.MERCADOPAGO, Subscription.Provider.NUVEMSHOP):
            BillingEvent.objects.create(provider=provider, external_id="fatura-9", kind="paid")
        self.assertEqual(BillingEvent.objects.count(), 2)
