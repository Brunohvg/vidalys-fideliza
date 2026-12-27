"""Casamento entre a assinatura do Mercado Pago e a loja.

O risco aqui não é falhar: é acertar a loja errada. A errada ganha crédito que
não comprou, e a certa continua bloqueada tendo pago. Por isso quase todo teste
abaixo verifica que, na dúvida, o sistema NÃO liga nada.
"""
from datetime import timedelta
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.billing import intents, mercadopago
from apps.billing.models import Plan, Subscription, SubscriptionIntent
from apps.tenants.models import Tenant

CARD = dict(FIDELIZA_MERCADOPAGO_ACCESS_TOKEN="token", FIDELIZA_MERCADOPAGO_WEBHOOK_SECRET="s")


def loja(slug, plano):
    tenant = Tenant.objects.create(name=slug, slug=slug)
    Subscription.objects.create(tenant=tenant, plan=plano,
                                state=Subscription.State.TRIALING)
    return tenant


class MatchTests(TestCase):
    def setUp(self):
        self.plan = Plan.objects.get(code="pro")
        Plan.objects.filter(code="pro").update(mercadopago_plan_id="plano-pro-la")
        self.plan.refresh_from_db()
        self.tenant = loja("padaria", self.plan)

    def _match(self, email="dono@padaria.com", plano="plano-pro-la"):
        return intents.match_for(payer_email=email, mercadopago_plan_id=plano)

    def test_the_email_matches_regardless_of_case_and_spaces(self):
        intents.open_intent(self.tenant, self.plan, "  Dono@Padaria.com ")
        self.assertIsNotNone(self._match())

    def test_two_different_stores_with_the_same_email_match_nothing(self):
        """Escolher a mais provável aqui é chutar de qual loja é o dinheiro."""
        outra = loja("mercearia", self.plan)
        intents.open_intent(self.tenant, self.plan, "dono@padaria.com")
        intents.open_intent(outra, self.plan, "dono@padaria.com")
        self.assertIsNone(self._match())

    def test_the_same_store_clicking_twice_still_matches(self):
        """Clicar duas vezes é uma loja só: a intenção antiga expira."""
        intents.open_intent(self.tenant, self.plan, "dono@padaria.com")
        intents.open_intent(self.tenant, self.plan, "dono@padaria.com")
        casada = self._match()
        self.assertIsNotNone(casada)
        self.assertEqual(
            SubscriptionIntent.objects.filter(
                status=SubscriptionIntent.Status.OPEN).count(), 1)

    def test_an_old_intent_never_matches(self):
        intent = intents.open_intent(self.tenant, self.plan, "dono@padaria.com")
        SubscriptionIntent.objects.filter(pk=intent.pk).update(
            created_at=timezone.now() - timedelta(days=SubscriptionIntent.LIFETIME_DAYS + 1))
        self.assertIsNone(self._match())

    def test_another_plan_does_not_match(self):
        intents.open_intent(self.tenant, self.plan, "dono@padaria.com")
        self.assertIsNone(self._match(plano="plano-de-outro"))

    def test_an_unknown_plan_matches_nothing(self):
        intents.open_intent(self.tenant, self.plan, "dono@padaria.com")
        self.assertIsNone(self._match(plano="plano-que-nao-existe"))

    def test_binding_points_the_store_at_the_provider(self):
        intent = intents.open_intent(self.tenant, self.plan, "dono@padaria.com")
        assinatura = intents.bind(intent, "preapproval-123")
        self.assertEqual(assinatura.provider, Subscription.Provider.MERCADOPAGO)
        self.assertEqual(assinatura.external_reference, "preapproval-123")
        intent.refresh_from_db()
        self.assertEqual(intent.status, SubscriptionIntent.Status.MATCHED)


@override_settings(**CARD)
class WebhookCorrelationTests(TestCase):
    def setUp(self):
        Plan.objects.filter(code="pro").update(mercadopago_plan_id="plano-pro-la")
        self.plan = Plan.objects.get(code="pro")
        self.tenant = loja("padaria", self.plan)

    def _send(self, resource, topic="subscription_preapproval"):
        corpo = {"type": topic, "data": {"id": str(resource.get("id"))}}
        with mock.patch.object(mercadopago, "verify_signature", return_value=True), \
             mock.patch.object(mercadopago, "fetch_resource", return_value=resource):
            return self.client.post(reverse("billing-mercadopago-webhook"), corpo,
                                    content_type="application/json")

    def test_the_first_notice_binds_through_the_intent(self):
        intents.open_intent(self.tenant, self.plan, "dono@padaria.com")
        resposta = self._send({"id": "pre-1", "status": "authorized",
                               "payer_email": "dono@padaria.com",
                               "preapproval_plan_id": "plano-pro-la"})
        self.assertEqual(resposta.status_code, 200)
        assinatura = Subscription.objects.get(tenant=self.tenant)
        self.assertEqual(assinatura.state, Subscription.State.ACTIVE)
        self.assertEqual(assinatura.external_reference, "pre-1")

    def test_later_notices_find_it_by_the_provider_id_without_any_intent(self):
        """Depois de ligada, renovação e cancelamento não dependem de intenção."""
        Subscription.objects.filter(tenant=self.tenant).update(
            provider=Subscription.Provider.MERCADOPAGO, external_reference="pre-1")
        self._send({"id": "pre-1", "status": "cancelled"})
        self.assertEqual(Subscription.objects.get(tenant=self.tenant).state,
                         Subscription.State.CANCELED)

    def test_a_subscription_nobody_asked_for_binds_to_nobody(self):
        resposta = self._send({"id": "pre-9", "status": "authorized",
                               "payer_email": "estranho@exemplo.com",
                               "preapproval_plan_id": "plano-pro-la"})
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(Subscription.objects.get(tenant=self.tenant).state,
                         Subscription.State.TRIALING)

    def test_an_ambiguous_email_leaves_both_stores_untouched(self):
        outra = loja("mercearia", self.plan)
        intents.open_intent(self.tenant, self.plan, "mesmo@email.com")
        intents.open_intent(outra, self.plan, "mesmo@email.com")
        self._send({"id": "pre-2", "status": "authorized",
                    "payer_email": "mesmo@email.com",
                    "preapproval_plan_id": "plano-pro-la"})
        for t in (self.tenant, outra):
            self.assertEqual(Subscription.objects.get(tenant=t).state,
                             Subscription.State.TRIALING)

    def test_a_payment_notice_never_binds_a_new_store(self):
        """Só o aviso de assinatura casa intenção; cobrança sozinha não."""
        intents.open_intent(self.tenant, self.plan, "dono@padaria.com")
        self._send({"id": "pay-1", "status": "processed"},
                   topic="subscription_authorized_payment")
        self.assertEqual(Subscription.objects.get(tenant=self.tenant).state,
                         Subscription.State.TRIALING)


class SubscribeLinkTests(TestCase):
    @override_settings(**CARD)
    def test_an_unpublished_plan_has_no_link(self):
        Plan.objects.filter(code="pro").update(mercadopago_plan_id="")
        with self.assertRaises(mercadopago.MercadoPagoError):
            mercadopago.subscribe_link(Plan.objects.get(code="pro"))

    @override_settings(**CARD)
    def test_a_plan_that_is_not_active_there_has_no_link(self):
        Plan.objects.filter(code="pro").update(mercadopago_plan_id="plano-pro-la")
        with mock.patch.object(mercadopago, "_request",
                               return_value={"status": "cancelled", "init_point": "x"}):
            with self.assertRaises(mercadopago.MercadoPagoError):
                mercadopago.subscribe_link(Plan.objects.get(code="pro"))

    @override_settings(**CARD)
    def test_a_link_outside_mercadopago_is_refused(self):
        Plan.objects.filter(code="pro").update(mercadopago_plan_id="plano-pro-la")
        with mock.patch.object(mercadopago, "_request", return_value={
                "status": "active", "init_point": "https://golpe.example.com/checkout"}):
            with self.assertRaises(mercadopago.MercadoPagoError):
                mercadopago.subscribe_link(Plan.objects.get(code="pro"))

    @override_settings(**CARD)
    def test_the_real_link_is_returned(self):
        Plan.objects.filter(code="pro").update(mercadopago_plan_id="plano-pro-la")
        url = "https://www.mercadopago.com.br/subscriptions/checkout?preapproval_plan_id=x"
        with mock.patch.object(mercadopago, "_request",
                               return_value={"status": "active", "init_point": url}):
            self.assertEqual(mercadopago.subscribe_link(Plan.objects.get(code="pro")), url)
