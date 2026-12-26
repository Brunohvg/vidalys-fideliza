"""O adaptador do Mercado Pago.

O risco deste arquivo não é cálculo, é confiança: aceitar aviso sem assinatura,
processar o mesmo aviso duas vezes, ou deixar o corpo do webhook decidir se uma
loja está paga. Os testes são quase todos sobre isso.
"""
import hashlib
import hmac
import json
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse

from apps.billing import mercadopago
from apps.billing.models import BillingEvent, Plan, Subscription
from apps.sales.test_online_redemption import FLAGS, StoreFixture

SECRET = "segredo-de-teste"
CONFIG = dict(FLAGS, FIDELIZA_MERCADOPAGO_ACCESS_TOKEN="token-de-teste",
              FIDELIZA_MERCADOPAGO_WEBHOOK_SECRET=SECRET,
              FIDELIZA_SITE_URL="https://fideliza.example")


def signature(resource_id, request_id="req-1", ts="1700000000"):
    manifest = f"id:{resource_id};request-id:{request_id};ts:{ts};"
    v1 = hmac.new(SECRET.encode(), manifest.encode(), hashlib.sha256).hexdigest()
    return {"HTTP_X_SIGNATURE": f"ts={ts},v1={v1}", "HTTP_X_REQUEST_ID": request_id}


@override_settings(**CONFIG)
class WebhookTests(StoreFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.plan = Plan.objects.get(code="pro")
        self.subscription = Subscription.objects.create(
            tenant=self.tenant, plan=self.plan,
            provider=Subscription.Provider.MERCADOPAGO,
            state=Subscription.State.TRIALING, external_reference="ref-loja-1")
        self.url = reverse("billing-mercadopago-webhook")

    def post(self, body, headers=None, resource_id="mp-1"):
        return self.client.post(self.url, data=json.dumps(body),
                                content_type="application/json",
                                **(headers if headers is not None else signature(resource_id)))

    def body(self, resource_id="mp-1", topic="subscription_preapproval"):
        return {"type": topic, "data": {"id": resource_id}}

    def test_an_unsigned_notice_is_refused(self):
        response = self.post(self.body(), headers={})
        self.assertEqual(response.status_code, 401)
        self.assertFalse(BillingEvent.objects.exists())

    def test_a_forged_signature_is_refused(self):
        bad = {"HTTP_X_SIGNATURE": "ts=1,v1=" + "0" * 64, "HTTP_X_REQUEST_ID": "req-1"}
        self.assertEqual(self.post(self.body(), headers=bad).status_code, 401)
        self.assertFalse(BillingEvent.objects.exists())

    @override_settings(FIDELIZA_MERCADOPAGO_WEBHOOK_SECRET="")
    def test_without_a_configured_secret_nothing_passes(self):
        """Segredo em branco não pode virar 'aceita tudo'."""
        self.assertEqual(self.post(self.body()).status_code, 401)

    def test_an_authorized_subscription_activates_the_store(self):
        with mock.patch.object(mercadopago, "fetch_resource",
                               return_value={"status": "authorized",
                                             "external_reference": "ref-loja-1"}):
            self.assertEqual(self.post(self.body()).status_code, 200)
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.state, Subscription.State.ACTIVE)

    def test_a_cancelled_subscription_stops_new_credit(self):
        with mock.patch.object(mercadopago, "fetch_resource",
                               return_value={"status": "cancelled",
                                             "external_reference": "ref-loja-1"}):
            self.post(self.body())
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.state, Subscription.State.CANCELED)
        self.assertIsNotNone(self.subscription.canceled_at)

    def test_the_same_notice_twice_is_processed_once(self):
        with mock.patch.object(mercadopago, "fetch_resource",
                               return_value={"status": "authorized",
                                             "external_reference": "ref-loja-1"}) as fetch:
            self.assertEqual(self.post(self.body()).status_code, 200)
            self.assertEqual(self.post(self.body()).status_code, 200)
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(BillingEvent.objects.count(), 1)

    def test_the_notice_body_cannot_decide_the_state(self):
        """Quem conhece o id não pode dizer que a loja está paga.

        O corpo manda 'authorized', mas a API diz 'cancelled'. Vale a API.
        """
        with mock.patch.object(mercadopago, "fetch_resource",
                               return_value={"status": "cancelled",
                                             "external_reference": "ref-loja-1"}):
            body = self.body()
            body["data"]["status"] = "authorized"
            self.post(body)
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.state, Subscription.State.CANCELED)

    def test_a_notice_for_a_subscription_that_is_not_ours_changes_nothing(self):
        with mock.patch.object(mercadopago, "fetch_resource",
                               return_value={"status": "authorized",
                                             "external_reference": "ref-de-outro"}):
            self.assertEqual(self.post(self.body()).status_code, 200)
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.state, Subscription.State.TRIALING)

    def test_when_mercado_pago_is_unreachable_we_ask_for_a_retry(self):
        with mock.patch.object(mercadopago, "fetch_resource",
                               side_effect=mercadopago.MercadoPagoError("fora do ar")):
            self.assertEqual(self.post(self.body()).status_code, 503)
        self.assertIsNone(BillingEvent.objects.get().processed_at)


@override_settings(**CONFIG)
class ClientTests(TestCase):
    def test_a_checkout_link_that_is_not_mercado_pago_is_refused(self):
        """Se o link não for do Mercado Pago, ele não vira botão para o lojista."""
        plan = Plan.objects.get(code="pro")
        plan.mercadopago_plan_id = "plano123"
        plan.save(update_fields=["mercadopago_plan_id"])
        for bad in ("http://mercadopago.com.br/x", "https://mercadopago.com.br.evil.invalid/x",
                    "https://evil.invalid/x", ""):
            with mock.patch.object(mercadopago, "_request",
                                   return_value={"init_point": bad, "id": "p1"}):
                with self.assertRaises(mercadopago.MercadoPagoError):
                    mercadopago.checkout_url(plan=plan, external_reference="r",
                                             payer_email="a@b.invalid")

    def test_a_real_mercado_pago_link_passes(self):
        plan = Plan.objects.get(code="pro")
        plan.mercadopago_plan_id = "plano123"
        plan.save(update_fields=["mercadopago_plan_id"])
        with mock.patch.object(mercadopago, "_request", return_value={
                "init_point": "https://www.mercadopago.com.br/subscriptions/checkout?x=1",
                "id": "pre-1"}):
            result = mercadopago.checkout_url(plan=plan, external_reference="r",
                                              payer_email="a@b.invalid")
        self.assertEqual(result["preapproval_id"], "pre-1")

    def test_an_identifier_from_outside_is_validated_before_entering_a_url(self):
        for bad in ("../../preapproval", "a b", "x" * 101, ""):
            with self.assertRaises(mercadopago.MercadoPagoError):
                mercadopago.fetch_preapproval(bad)

    @override_settings(FIDELIZA_MERCADOPAGO_ACCESS_TOKEN="")
    def test_without_a_token_it_says_so_instead_of_failing_obscurely(self):
        self.assertFalse(mercadopago.configured())
        with self.assertRaises(mercadopago.MercadoPagoError):
            mercadopago.fetch_preapproval("abc123")

    @override_settings(FIDELIZA_SITE_URL="http://inseguro.example")
    def test_a_non_https_site_url_is_refused(self):
        plan = Plan.objects.get(code="pro")
        with self.assertRaises(mercadopago.MercadoPagoError):
            mercadopago.plan_payload(plan)
