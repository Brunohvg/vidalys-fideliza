"""O adaptador do Mercado Pago.

O risco deste arquivo não é cálculo, é confiança: aceitar aviso sem assinatura,
processar o mesmo aviso duas vezes, ou deixar o corpo do webhook decidir se uma
loja está paga. Os testes são quase todos sobre isso.
"""
import hashlib
import hmac
import json
import uuid
from datetime import timedelta
from io import StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.billing import mercadopago
from apps.billing.models import Plan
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

    def _pix_paid(self, *, reference=None, status="approved"):
        """Aviso de pagamento avulso, como o Mercado Pago manda para Pix e boleto."""
        if reference is None:
            reference = mercadopago.one_off_reference(self.tenant.pk)
        with mock.patch.object(mercadopago, "fetch_resource",
                               return_value={"status": status, "id": "pay-1",
                                             "external_reference": reference}):
            return self.post(self.body(resource_id="pay-1", topic="payment"),
                             resource_id="pay-1")

    def test_an_approved_pix_buys_one_cycle(self):
        """Pix e boleto não renovam sozinhos: cada pagamento compra um mês."""
        self.assertEqual(self._pix_paid().status_code, 200)
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.state, Subscription.State.ACTIVE)
        sobra = self.subscription.current_period_end - timezone.now()
        self.assertGreater(sobra, timedelta(days=29))
        self.assertLess(sobra, timedelta(days=31))

    def test_paying_early_adds_to_what_was_left_instead_of_throwing_it_away(self):
        """Quem paga adiantado não perde os dias que ainda tinha."""
        self.subscription.current_period_end = timezone.now() + timedelta(days=10)
        self.subscription.state = Subscription.State.ACTIVE
        self.subscription.save()
        self.assertEqual(self._pix_paid().status_code, 200)
        self.subscription.refresh_from_db()
        sobra = self.subscription.current_period_end - timezone.now()
        self.assertGreater(sobra, timedelta(days=39))

    def test_a_pending_pix_does_not_pay_anything(self):
        """Boleto emitido não é boleto pago. Só `approved` compra ciclo."""
        self.assertEqual(self._pix_paid(status="pending").status_code, 200)
        self.subscription.refresh_from_db()
        self.assertIsNone(self.subscription.current_period_end)
        self.assertEqual(self.subscription.state, Subscription.State.TRIALING)

    def test_a_payment_pointing_at_another_store_pays_nobody(self):
        """A referência decide a loja, e ela vem da API - não do corpo do aviso."""
        outra = uuid.uuid4()
        resposta = self._pix_paid(reference=mercadopago.one_off_reference(outra))
        self.assertEqual(resposta.status_code, 200)
        self.subscription.refresh_from_db()
        self.assertIsNone(self.subscription.current_period_end)

    def test_a_payment_with_a_foreign_reference_is_ignored(self):
        """Pagamento que não é nosso não vira assinatura de ninguém."""
        self.assertEqual(self._pix_paid(reference="pedido-da-loja-123").status_code, 200)
        self.subscription.refresh_from_db()
        self.assertIsNone(self.subscription.current_period_end)

    def test_the_same_payment_notice_twice_pays_one_cycle_only(self):
        """O Mercado Pago reenvia. Reenvio não pode comprar um mês a mais."""
        self.assertEqual(self._pix_paid().status_code, 200)
        self.subscription.refresh_from_db()
        primeiro = self.subscription.current_period_end
        self.assertEqual(self._pix_paid().status_code, 200)
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.current_period_end, primeiro)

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
                                   return_value={"status": "active", "init_point": bad}):
                with self.assertRaises(mercadopago.MercadoPagoError):
                    mercadopago.subscribe_link(plan)

    def test_a_real_mercado_pago_link_passes(self):
        plan = Plan.objects.get(code="pro")
        plan.mercadopago_plan_id = "plano123"
        plan.save(update_fields=["mercadopago_plan_id"])
        url = "https://www.mercadopago.com.br/subscriptions/checkout?x=1"
        with mock.patch.object(mercadopago, "_request",
                               return_value={"status": "active", "init_point": url}):
            self.assertEqual(mercadopago.subscribe_link(plan), url)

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


class PublishPlansCommandTests(TestCase):
    """O comando que publica plano: o risco é publicar duas vezes."""

    def setUp(self):
        self.boss = get_user_model().objects.create_superuser(
            username="chefe-planos", email="chefe@exemplo.com", password="x")

    def _run(self, **kwargs):
        out = StringIO()
        call_command("publish_mercadopago_plans", stdout=out, **kwargs)
        return out.getvalue()

    @override_settings(FIDELIZA_MERCADOPAGO_ACCESS_TOKEN="")
    def test_without_a_credential_it_refuses_instead_of_half_publishing(self):
        with self.assertRaises(CommandError):
            self._run(by="chefe-planos", confirm=True)

    @override_settings(FIDELIZA_MERCADOPAGO_ACCESS_TOKEN="token-de-teste",
                       FIDELIZA_MERCADOPAGO_WEBHOOK_SECRET="segredo-de-teste")
    def test_without_confirm_it_publishes_nothing(self):
        with mock.patch.object(mercadopago, "publish_plan") as publish:
            texto = self._run(by="chefe-planos")
        publish.assert_not_called()
        self.assertIn("Nada foi publicado", texto)

    @override_settings(FIDELIZA_MERCADOPAGO_ACCESS_TOKEN="token-de-teste",
                       FIDELIZA_MERCADOPAGO_WEBHOOK_SECRET="segredo-de-teste")
    def test_a_plan_already_published_is_never_sent_twice(self):
        """Plano duplicado lá vira cobrança duplicada aqui."""
        Plan.objects.filter(code="pro").update(mercadopago_plan_id="plano-ja-la")
        enviados = []
        with mock.patch.object(mercadopago, "publish_plan",
                               side_effect=lambda p: enviados.append(p.code) or "novo"):
            self._run(by="chefe-planos", confirm=True)
        self.assertNotIn("pro", enviados)
        self.assertIn("start", enviados)

    @override_settings(FIDELIZA_MERCADOPAGO_ACCESS_TOKEN="token-de-teste",
                       FIDELIZA_MERCADOPAGO_WEBHOOK_SECRET="segredo-de-teste")
    def test_republish_is_the_only_way_to_touch_a_published_plan(self):
        Plan.objects.all().exclude(code="pro").delete()
        Plan.objects.filter(code="pro").update(mercadopago_plan_id="plano-ja-la")
        enviados = []
        with mock.patch.object(mercadopago, "publish_plan",
                               side_effect=lambda p: enviados.append(p.code) or "mesmo"):
            self._run(by="chefe-planos", confirm=True, republish=True)
        self.assertEqual(enviados, ["pro"])

    @override_settings(FIDELIZA_MERCADOPAGO_ACCESS_TOKEN="token-de-teste",
                       FIDELIZA_MERCADOPAGO_WEBHOOK_SECRET="segredo-de-teste")
    def test_a_refusal_stops_the_run_instead_of_guessing(self):
        """Parar no primeiro erro: o operador precisa saber onde parou."""
        with mock.patch.object(mercadopago, "publish_plan",
                               side_effect=mercadopago.MercadoPagoError("recusado")):
            with self.assertRaises(CommandError):
                self._run(by="chefe-planos", confirm=True)

    @override_settings(FIDELIZA_MERCADOPAGO_ACCESS_TOKEN="token-de-teste",
                       FIDELIZA_MERCADOPAGO_WEBHOOK_SECRET="segredo-de-teste")
    def test_only_an_active_superuser_publishes(self):
        get_user_model().objects.create_user(username="comum", password="x")
        with self.assertRaises(CommandError):
            self._run(by="comum", confirm=True)


class HalfConfiguredTests(TestCase):
    """Meia configuração é o estado perigoso: cartão ligado, aviso recusado."""

    @override_settings(FIDELIZA_MERCADOPAGO_ACCESS_TOKEN="token",
                       FIDELIZA_MERCADOPAGO_WEBHOOK_SECRET="")
    def test_a_token_without_a_webhook_secret_does_not_turn_the_card_on(self):
        """Senão a loja paga, o aviso é recusado, e ela fica bloqueada tendo pago."""
        self.assertFalse(mercadopago.configured())

    @override_settings(FIDELIZA_MERCADOPAGO_ACCESS_TOKEN="",
                       FIDELIZA_MERCADOPAGO_WEBHOOK_SECRET="segredo")
    def test_a_secret_without_a_token_does_not_turn_the_card_on(self):
        self.assertFalse(mercadopago.configured())

    @override_settings(FIDELIZA_MERCADOPAGO_ACCESS_TOKEN="token",
                       FIDELIZA_MERCADOPAGO_WEBHOOK_SECRET="segredo")
    def test_with_both_the_card_is_offered(self):
        self.assertTrue(mercadopago.configured())
