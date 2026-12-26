"""O painel do operador: quem entra, o que ele mostra e o que ele deixa mudar.

O risco deste app não é cálculo errado, é porta aberta: ele é o único lugar do
sistema que lê todas as lojas. Por isso a maior parte destes testes é sobre
quem NÃO entra.
"""
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.billing.models import Plan, Subscription
from apps.nuvemshop.models import NuvemshopOrderRecheck
from apps.nuvemshop.order_webhook_models import OrderWebhookEvent
from apps.sales.models import CounterPilot, SaleRecord
from apps.sales.policy import COMMERCIAL, TEST
from apps.sales.test_online_redemption import FLAGS, StoreFixture
from apps.tenants.models import Tenant, TenantMembership
from .panel import overview


@override_settings(**FLAGS)
class OperatorAccessTests(StoreFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.url = reverse("operator-stores")
        self.client = APIClient()

    def test_anonymous_gets_nothing(self):
        self.assertIn(self.client.get(self.url).status_code, (401, 403))

    def test_store_owner_is_not_an_operator(self):
        TenantMembership.objects.create(tenant=self.tenant, user=self.owner,
                                        role=TenantMembership.Role.OWNER)
        self.client.force_authenticate(self.owner)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_inactive_superuser_gets_nothing(self):
        boss = get_user_model().objects.create_user(
            username="ex-boss", is_superuser=True, is_staff=True, is_active=False)
        self.client.force_authenticate(boss)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_superuser_sees_every_store(self):
        Tenant.objects.create(name="Outra Loja", slug="outra-loja", status=Tenant.Status.ACTIVE)
        boss = get_user_model().objects.create_user(username="boss", is_superuser=True, is_staff=True)
        self.client.force_authenticate(boss)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        slugs = {row["slug"] for row in response.data["stores"]}
        self.assertEqual(slugs, {"loja-online", "outra-loja"})


@override_settings(**FLAGS)
class OperatorPanelTests(StoreFixture, TestCase):
    """O painel é uma lista de pendências: o que ele aponta tem que ser verdade."""

    def test_store_with_nothing_wrong_reports_no_review_queue(self):
        row = next(r for r in overview()["stores"] if r["slug"] == "loja-online")
        self.assertEqual(row["reviews"]["pending"], 0)
        self.assertEqual(row["participants"]["active"], 1)
        self.assertTrue(row["integration"]["connected"])

    def test_review_stuck_for_days_becomes_a_high_pendency(self):
        sale = SaleRecord.objects.create(
            tenant=self.tenant, participant=self.ana, channel=SaleRecord.Channel.COUNTER,
            external_reference="balcao-1", eligible_amount_cents=5000,
            state=SaleRecord.State.AWAITING_REVIEW, submitted_by=self.owner)
        SaleRecord.objects.filter(pk=sale.pk).update(created_at=timezone.now() - timedelta(days=4))
        row = next(r for r in overview()["stores"] if r["slug"] == "loja-online")
        pendency = next(a for a in row["attention"] if a["code"] == "conferencia_parada")
        self.assertEqual(pendency["level"], "alto")
        self.assertIn("4 dia", pendency["text"])

    def test_fresh_review_is_not_a_pendency_yet(self):
        SaleRecord.objects.create(
            tenant=self.tenant, participant=self.ana, channel=SaleRecord.Channel.COUNTER,
            external_reference="balcao-2", eligible_amount_cents=5000,
            state=SaleRecord.State.AWAITING_REVIEW, submitted_by=self.owner)
        row = next(r for r in overview()["stores"] if r["slug"] == "loja-online")
        self.assertEqual(row["reviews"]["pending"], 1)
        self.assertNotIn("conferencia_parada", {a["code"] for a in row["attention"]})

    def test_connected_store_with_no_event_ever_is_flagged(self):
        row = next(r for r in overview()["stores"] if r["slug"] == "loja-online")
        self.assertIn("sem_evento", {a["code"] for a in row["attention"]})

    def test_quiet_webhook_is_flagged_by_how_long_it_has_been_quiet(self):
        event = OrderWebhookEvent.objects.create(
            tenant=self.tenant, store_id="555", order_id="1",
            topic=OrderWebhookEvent.Topic.PAID, dedupe_key="k1")
        OrderWebhookEvent.objects.filter(pk=event.pk).update(
            received_at=timezone.now() - timedelta(days=11))
        row = next(r for r in overview()["stores"] if r["slug"] == "loja-online")
        pendency = next(a for a in row["attention"] if a["code"] == "webhook_silencioso")
        self.assertIn("11 dia", pendency["text"])

    def test_stuck_recheck_is_flagged(self):
        event = OrderWebhookEvent.objects.create(
            tenant=self.tenant, store_id="555", order_id="2",
            topic=OrderWebhookEvent.Topic.PAID, dedupe_key="k2")
        OrderWebhookEvent.objects.filter(pk=event.pk).update(
            received_at=timezone.now() - timedelta(hours=9))
        NuvemshopOrderRecheck.objects.create(event=event, status="pending")
        row = next(r for r in overview()["stores"] if r["slug"] == "loja-online")
        self.assertIn("reconsulta_presa", {a["code"] for a in row["attention"]})

    def test_late_subscription_is_the_most_urgent_line(self):
        plan = Plan.objects.create(code="pro", name="Pro", price_cents=14900)
        Subscription.objects.create(tenant=self.tenant, plan=plan,
                                    state=Subscription.State.PAST_DUE)
        row = next(r for r in overview()["stores"] if r["slug"] == "loja-online")
        self.assertEqual(row["attention"][0]["code"], "assinatura")

    def test_store_over_plan_limit_is_warned_not_blocked(self):
        plan = Plan.objects.create(code="mini", name="Mini", price_cents=7900, max_participants=0)
        Subscription.objects.create(tenant=self.tenant, plan=plan,
                                    state=Subscription.State.ACTIVE)
        row = next(r for r in overview()["stores"] if r["slug"] == "loja-online")
        pendency = next(a for a in row["attention"] if a["code"] == "acima_do_plano")
        self.assertEqual(pendency["level"], "baixo")
        self.assertTrue(row["subscription"]["grants_allowed"])

    def test_stores_with_the_worst_problem_come_first(self):
        calm = Tenant.objects.create(name="Aaa Loja Calma", slug="loja-calma",
                                     status=Tenant.Status.ACTIVE)
        CounterPilot.objects.create(tenant=calm, active=True, updated_by=self.owner)
        plan = Plan.objects.create(code="pro", name="Pro", price_cents=14900)
        Subscription.objects.create(tenant=self.tenant, plan=plan,
                                    state=Subscription.State.PAST_DUE)
        rows = overview()["stores"]
        # "Aaa" viria antes por ordem alfabética; urgência pesa mais que alfabeto.
        self.assertEqual(rows[0]["slug"], "loja-online")
        self.assertEqual(overview()["totals"]["high"], 1)

    def test_cost_per_store_has_a_ceiling(self):
        """O painel consulta por loja de propósito. Este teste é o teto desse custo.

        Participantes, conferência, vendas e eventos saem em uma consulta para
        todas as lojas juntas. Assinatura, requisitos e prontidão para comercial
        não: dependem do regulamento, da regra e da integração de cada loja.
        O teto aqui existe para que ninguém transforme dez em cinquenta sem
        perceber. Ver a nota de custo no topo de `panel.py`.
        """
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as one_store:
            overview()
        for index in range(5):
            extra = Tenant.objects.create(name=f"Loja {index}", slug=f"loja-{index}",
                                          status=Tenant.Status.ACTIVE)
            CounterPilot.objects.create(tenant=extra, active=True, updated_by=self.owner)
        with CaptureQueriesContext(connection) as six_stores:
            overview()
        per_store = (len(six_stores.captured_queries) - len(one_store.captured_queries)) / 5
        self.assertLess(per_store, 12, f"{per_store:.1f} consultas por loja")


@override_settings(**FLAGS)
class OperatorActionTests(StoreFixture, TestCase):
    """As duas ações que hoje exigem SSH."""

    def setUp(self):
        super().setUp()
        self.boss = get_user_model().objects.create_user(
            username="boss", is_superuser=True, is_staff=True)
        self.client = APIClient()
        self.client.force_authenticate(self.boss)
        self.operation = reverse("operator-store-operation", args=["loja-online"])
        self.subscription = reverse("operator-store-subscription", args=["loja-online"])

    def mode(self):
        return CounterPilot.objects.get(tenant=self.tenant).operation_mode

    def test_commercial_needs_the_word_typed(self):
        response = self.client.post(self.operation, {"mode": COMMERCIAL}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.mode(), TEST)

    def test_commercial_refuses_when_requirements_are_missing(self):
        CounterPilot.objects.filter(tenant=self.tenant).update(active=False)
        response = self.client.post(self.operation,
                                    {"mode": COMMERCIAL, "confirm": "COMMERCIAL"}, format="json")
        self.assertEqual(response.status_code, 409)
        self.assertIn("requisitos", response.data["detail"].lower())
        self.assertEqual(self.mode(), TEST)

    def test_back_to_test_is_always_accepted(self):
        CounterPilot.objects.filter(tenant=self.tenant).update(
            operation_mode=COMMERCIAL, commercial_at=timezone.now())
        response = self.client.post(self.operation,
                                    {"mode": TEST, "confirm": "TEST"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.mode(), TEST)
        self.assertIsNone(CounterPilot.objects.get(tenant=self.tenant).commercial_at)

    def test_owner_cannot_release_their_own_store(self):
        TenantMembership.objects.create(tenant=self.tenant, user=self.owner,
                                        role=TenantMembership.Role.OWNER)
        self.client.force_authenticate(self.owner)
        response = self.client.post(self.operation,
                                    {"mode": COMMERCIAL, "confirm": "COMMERCIAL"}, format="json")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.mode(), TEST)

    def test_unknown_field_is_refused_instead_of_ignored(self):
        response = self.client.post(self.operation,
                                    {"mode": TEST, "confirm": "TEST", "per_sale_cap_points": 99999},
                                    format="json")
        self.assertEqual(response.status_code, 400)

    def test_registering_a_paid_month_opens_granting_again(self):
        plan = Plan.objects.create(code="pro", name="Pro", price_cents=14900)
        Subscription.objects.create(tenant=self.tenant, plan=plan,
                                    state=Subscription.State.PAST_DUE)
        until = (timezone.now() + timedelta(days=30)).date().isoformat()
        response = self.client.post(self.subscription,
                                    {"paid_until": until, "note": "Pix conferido",
                                     "confirm": "CONFIRMO"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["subscription"]["grants_allowed"])

    def test_subscription_needs_the_word_typed(self):
        plan = Plan.objects.create(code="pro", name="Pro", price_cents=14900)
        Subscription.objects.create(tenant=self.tenant, plan=plan,
                                    state=Subscription.State.PAST_DUE)
        response = self.client.post(self.subscription, {"state": "active"}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Subscription.objects.get(tenant=self.tenant).state,
                         Subscription.State.PAST_DUE)

    def test_subscription_cannot_be_used_to_write_any_field(self):
        plan = Plan.objects.create(code="pro", name="Pro", price_cents=14900)
        Subscription.objects.create(tenant=self.tenant, plan=plan,
                                    state=Subscription.State.ACTIVE)
        response = self.client.post(self.subscription,
                                    {"grace_days": 9000, "confirm": "CONFIRMO"}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Subscription.objects.get(tenant=self.tenant).grace_days, 5)

    def test_plans_list_feeds_the_screen(self):
        Plan.objects.create(code="pro", name="Pro", price_cents=14900)
        response = self.client.get(reverse("operator-plans"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual([p["code"] for p in response.data["plans"]], ["pro"])
        self.assertIn("past_due", [s["value"] for s in response.data["states"]])
