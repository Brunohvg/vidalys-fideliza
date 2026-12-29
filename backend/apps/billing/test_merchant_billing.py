"""O lojista escolhendo plano. O risco aqui é ele se desbloquear sozinho.

Se trocar de plano reabrisse uma loja em atraso, a regra de cobrança inteira
viraria enfeite: bastaria trocar de plano para voltar a conceder crédito.
"""
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.billing import mercadopago
from apps.billing.models import Plan, Subscription
from apps.sales.test_online_redemption import FLAGS, StoreFixture
from apps.tenants.models import TenantMembership


CONFIG = dict(FLAGS, FIDELIZA_MERCADOPAGO_ACCESS_TOKEN="token-de-teste",
              FIDELIZA_MERCADOPAGO_WEBHOOK_SECRET="segredo-de-teste",
              FIDELIZA_SITE_URL="https://fideliza.example")


@override_settings(**FLAGS)
class MerchantBillingTests(StoreFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.membership = TenantMembership.objects.create(
            tenant=self.tenant, user=self.owner, role=TenantMembership.Role.OWNER)
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        self.plans_url = reverse("billing-plans", args=[self.tenant.pk])
        self.choose_url = reverse("billing-choose", args=[self.tenant.pk])

    def test_the_three_plans_are_seeded_and_listed_cheapest_first(self):
        response = self.client.get(self.plans_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual([p["code"] for p in response.data["plans"]], ["start", "pro", "max"])
        self.assertEqual(response.data["plans"][0]["price_cents"], 7900)
        self.assertIsNone(response.data["plans"][2]["max_participants"])   # Max não tem teto

    def test_the_screen_is_told_payment_is_not_automatic(self):
        """A tela não pode fingir que cobra sozinha enquanto não cobra."""
        response = self.client.get(self.plans_url)
        self.assertEqual(response.data["payment"],
                         {"automatic": False, "how": "pix_manual", "methods": []})

    # Cartão exige token E segredo: meia configuração não liga a cobrança.
    @override_settings(FIDELIZA_MERCADOPAGO_ACCESS_TOKEN="token-de-teste",
                       FIDELIZA_MERCADOPAGO_WEBHOOK_SECRET="segredo-de-teste")
    def test_with_a_card_credential_the_screen_says_so(self):
        response = self.client.get(self.plans_url)
        # 'card' deixou de ser verdade: com credencial a tela oferece os três
        # meios, e o que muda entre eles é renovar sozinho ou não.
        pagamento = response.data["payment"]
        self.assertTrue(pagamento["automatic"])
        self.assertEqual(pagamento["how"], "mercadopago")
        self.assertEqual({m["id"]: m["renews"] for m in pagamento["methods"]},
                         {"card": True, "pix": False, "boleto": False})

    def test_first_choice_starts_a_trial_without_a_card(self):
        response = self.client.post(self.choose_url, {"plan_code": "pro"}, format="json")
        self.assertEqual(response.status_code, 200)
        subscription = Subscription.objects.get(tenant=self.tenant)
        self.assertEqual(subscription.plan.code, "pro")
        self.assertEqual(subscription.state, Subscription.State.TRIALING)
        self.assertEqual(subscription.provider, Subscription.Provider.MANUAL)
        self.assertTrue(response.data["subscription"]["grants_allowed"])

    def test_a_late_store_cannot_unblock_itself_by_changing_plan(self):
        plan = Plan.objects.get(code="start")
        Subscription.objects.create(tenant=self.tenant, plan=plan,
                                    state=Subscription.State.PAST_DUE)
        response = self.client.post(self.choose_url, {"plan_code": "max"}, format="json")
        self.assertEqual(response.status_code, 200)
        subscription = Subscription.objects.get(tenant=self.tenant)
        self.assertEqual(subscription.plan.code, "max")               # o plano muda
        self.assertEqual(subscription.state, Subscription.State.PAST_DUE)  # o bloqueio não
        self.assertFalse(response.data["subscription"]["grants_allowed"])

    def test_a_canceled_store_stays_canceled_when_it_picks_a_plan(self):
        plan = Plan.objects.get(code="pro")
        Subscription.objects.create(tenant=self.tenant, plan=plan,
                                    state=Subscription.State.CANCELED,
                                    canceled_at=timezone.now())
        self.client.post(self.choose_url, {"plan_code": "start"}, format="json")
        self.assertEqual(Subscription.objects.get(tenant=self.tenant).state,
                         Subscription.State.CANCELED)

    def test_an_analyst_cannot_choose_the_plan(self):
        analyst = get_user_model().objects.create_user(username="analista")
        TenantMembership.objects.create(tenant=self.tenant, user=analyst,
                                        role=TenantMembership.Role.ANALYST)
        self.client.force_authenticate(analyst)
        response = self.client.post(self.choose_url, {"plan_code": "pro"}, format="json")
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Subscription.objects.filter(tenant=self.tenant).exists())

    def test_someone_from_another_store_sees_nothing(self):
        stranger = get_user_model().objects.create_user(username="de-fora")
        self.client.force_authenticate(stranger)
        self.assertEqual(self.client.get(self.plans_url).status_code, 404)
        self.assertEqual(self.client.post(self.choose_url, {"plan_code": "pro"},
                                          format="json").status_code, 404)

    def test_unknown_plan_and_unknown_field_are_refused(self):
        self.assertEqual(self.client.post(self.choose_url, {"plan_code": "gratis"},
                                          format="json").status_code, 404)
        self.assertEqual(self.client.post(self.choose_url, {"plan_code": "pro", "state": "active"},
                                          format="json").status_code, 400)
        self.assertFalse(Subscription.objects.filter(tenant=self.tenant).exists())


@override_settings(**CONFIG)
class PayEndpointTests(StoreFixture, TestCase):
    """O link de pagamento. Esta rota não marca nada como pago - quem paga é o webhook."""

    def setUp(self):
        super().setUp()
        self.plan = Plan.objects.get(code="pro")
        Subscription.objects.create(tenant=self.tenant, plan=self.plan,
                                    state=Subscription.State.TRIALING)
        TenantMembership.objects.create(tenant=self.tenant, user=self.owner,
                                        role=TenantMembership.Role.OWNER)
        self.url = reverse("billing-pay", args=[self.tenant.pk])
        self.client = APIClient()
        self.client.force_authenticate(self.owner)

    def test_pix_opens_a_checkout_and_pays_nothing_yet(self):
        with mock.patch.object(mercadopago, "one_off_link",
                               return_value="https://www.mercadopago.com.br/checkout/x") as link:
            resposta = self.client.post(self.url, {"method": "pix"},
                                        content_type="application/json")
        self.assertEqual(resposta.status_code, 200)
        self.assertFalse(resposta.json()["renews"])            # Pix não renova sozinho
        self.assertEqual(link.call_args.kwargs["tenant_id"], self.tenant.pk)
        sub = Subscription.objects.get(tenant=self.tenant)
        self.assertIsNone(sub.current_period_end)              # abrir checkout não paga
        self.assertEqual(sub.state, Subscription.State.TRIALING)

    def test_card_says_it_renews(self):
        with mock.patch.object(mercadopago, "subscribe_link",
                               return_value="https://www.mercadopago.com.br/checkout/y"):
            resposta = self.client.post(self.url, {"method": "card"},
                                        content_type="application/json")
        self.assertTrue(resposta.json()["renews"])

    def test_an_unknown_method_is_refused(self):
        resposta = self.client.post(self.url, {"method": "cheque"},
                                    content_type="application/json")
        self.assertEqual(resposta.status_code, 400)

    def test_someone_from_another_store_gets_nothing(self):
        outro = get_user_model().objects.create_user(username="forasteiro-pay")
        self.client.force_authenticate(outro)
        self.assertEqual(self.client.post(self.url, {"method": "pix"},
                                          content_type="application/json").status_code, 404)

    @override_settings(FIDELIZA_MERCADOPAGO_WEBHOOK_SECRET="")
    def test_without_full_credentials_the_screen_offers_nothing(self):
        """Meia configuração vale como nenhuma: botão que não cobra é pior que nenhum botão."""
        self.assertEqual(self.client.post(self.url, {"method": "pix"},
                                          content_type="application/json").status_code, 409)
        planos = self.client.get(reverse("billing-plans", args=[self.tenant.pk]))
        self.assertEqual(planos.json()["payment"]["methods"], [])
