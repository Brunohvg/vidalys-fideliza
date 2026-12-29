"""O catálogo de planos no painel.

O risco aqui não é CRUD, é dinheiro: preço que diverge do provedor em silêncio,
plano desativado com loja dentro, e código renomeado órfanando referências.
"""
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.billing import mercadopago
from apps.billing.models import Plan, Subscription
from apps.tenants.models import Tenant

CARD = dict(FIDELIZA_MERCADOPAGO_ACCESS_TOKEN="token-de-teste",
            FIDELIZA_MERCADOPAGO_WEBHOOK_SECRET="segredo-de-teste")


class PlanCatalogTests(TestCase):
    def setUp(self):
        self.boss = get_user_model().objects.create_superuser(
            username="chefe", email="chefe@exemplo.com", password="x")
        self.client.force_login(self.boss)

    def _post(self, url, **payload):
        return self.client.post(url, payload, content_type="application/json")

    # ---------- quem entra ----------

    def test_a_merchant_never_reaches_the_catalog(self):
        self.client.logout()
        comum = get_user_model().objects.create_user(username="lojista", password="x")
        self.client.force_login(comum)
        self.assertEqual(self.client.get(reverse("operator-plans")).status_code, 403)

    # ---------- criar ----------

    def test_creating_a_plan_requires_typing_the_confirmation(self):
        resposta = self._post(reverse("operator-plans"),
                              code="novo", name="Novo", price_cents=1000)
        self.assertEqual(resposta.status_code, 400)
        self.assertFalse(Plan.objects.filter(code="novo").exists())

    def test_a_created_plan_starts_unpublished(self):
        resposta = self._post(reverse("operator-plans"), code="novo", name="Novo",
                              price_cents=1000, confirm="CONFIRMO")
        self.assertEqual(resposta.status_code, 201)
        self.assertFalse(resposta.data["plan"]["published"])
        self.assertFalse(resposta.data["plan"]["needs_republish"])

    def test_a_price_of_zero_is_refused(self):
        resposta = self._post(reverse("operator-plans"), code="gratis", name="Grátis",
                              price_cents=0, confirm="CONFIRMO")
        self.assertEqual(resposta.status_code, 409)

    def test_a_duplicate_code_is_refused(self):
        resposta = self._post(reverse("operator-plans"), code="pro", name="Outro",
                              price_cents=1000, confirm="CONFIRMO")
        self.assertEqual(resposta.status_code, 409)

    # ---------- editar ----------

    def test_the_code_can_never_be_edited(self):
        """Renomear o código órfanaria toda referência ao plano."""
        resposta = self._post(reverse("operator-plan", args=["pro"]),
                              code="outro", confirm="CONFIRMO")
        self.assertEqual(resposta.status_code, 400)
        self.assertTrue(Plan.objects.filter(code="pro").exists())

    def test_changing_the_price_of_a_published_plan_warns_that_the_provider_still_charges_the_old_one(self):
        Plan.objects.filter(code="pro").update(
            mercadopago_plan_id="plano-la", mercadopago_price_cents=14900)
        resposta = self._post(reverse("operator-plan", args=["pro"]),
                              price_cents=19900, confirm="CONFIRMO")
        self.assertEqual(resposta.status_code, 200)
        self.assertTrue(resposta.data["plan"]["needs_republish"])
        self.assertEqual(resposta.data["plan"]["published_price_cents"], 14900)
        self.assertTrue(any("republicar" in w for w in resposta.data["warnings"]))

    def test_a_plan_with_a_live_store_cannot_be_deactivated(self):
        """Desativar some com ele da tela; a loja ficaria num plano invisível."""
        tenant = Tenant.objects.create(name="Loja", slug="loja")
        Subscription.objects.create(tenant=tenant, plan=Plan.objects.get(code="pro"),
                                    state=Subscription.State.ACTIVE)
        resposta = self._post(reverse("operator-plan", args=["pro"]),
                              active=False, confirm="CONFIRMO")
        self.assertEqual(resposta.status_code, 409)
        self.assertTrue(Plan.objects.get(code="pro").active)

    def test_a_plan_whose_only_store_cancelled_can_be_deactivated(self):
        tenant = Tenant.objects.create(name="Loja", slug="loja")
        Subscription.objects.create(tenant=tenant, plan=Plan.objects.get(code="pro"),
                                    state=Subscription.State.CANCELED)
        resposta = self._post(reverse("operator-plan", args=["pro"]),
                              active=False, confirm="CONFIRMO")
        self.assertEqual(resposta.status_code, 200)
        self.assertFalse(Plan.objects.get(code="pro").active)

    # ---------- publicar ----------

    @override_settings(**CARD)
    def test_publishing_needs_its_own_confirmation_word(self):
        """CONFIRMO não publica: mandar cobrança para o provedor é outro ato."""
        with mock.patch.object(mercadopago, "publish_plan") as publish:
            resposta = self._post(reverse("operator-plan-publish", args=["pro"]),
                                  confirm="CONFIRMO")
        self.assertEqual(resposta.status_code, 400)
        publish.assert_not_called()

    @override_settings(FIDELIZA_MERCADOPAGO_ACCESS_TOKEN="",
                       FIDELIZA_MERCADOPAGO_WEBHOOK_SECRET="")
    def test_without_a_credential_publishing_is_refused(self):
        with mock.patch.object(mercadopago, "publish_plan") as publish:
            resposta = self._post(reverse("operator-plan-publish", args=["pro"]),
                                  confirm="PUBLICAR")
        self.assertEqual(resposta.status_code, 409)
        publish.assert_not_called()

    @override_settings(**CARD)
    def test_an_inactive_plan_is_never_published(self):
        Plan.objects.filter(code="pro").update(active=False)
        with mock.patch.object(mercadopago, "publish_plan") as publish:
            resposta = self._post(reverse("operator-plan-publish", args=["pro"]),
                                  confirm="PUBLICAR")
        self.assertEqual(resposta.status_code, 409)
        publish.assert_not_called()

    @override_settings(**CARD)
    def test_publishing_clears_the_divergence(self):
        Plan.objects.filter(code="pro").update(
            mercadopago_plan_id="plano-la", mercadopago_price_cents=14900,
            price_cents=19900)

        def publicou(plan):
            plan.mercadopago_price_cents = plan.price_cents
            plan.save(update_fields=["mercadopago_price_cents"])
            return "plano-la"

        with mock.patch.object(mercadopago, "publish_plan", side_effect=publicou):
            resposta = self._post(reverse("operator-plan-publish", args=["pro"]),
                                  confirm="PUBLICAR")
        self.assertEqual(resposta.status_code, 200)
        self.assertFalse(resposta.data["plan"]["needs_republish"])

    @override_settings(**CARD)
    def test_a_refusal_from_the_provider_does_not_become_a_500(self):
        with mock.patch.object(mercadopago, "publish_plan",
                               side_effect=mercadopago.MercadoPagoError("recusado")):
            resposta = self._post(reverse("operator-plan-publish", args=["pro"]),
                                  confirm="PUBLICAR")
        self.assertEqual(resposta.status_code, 409)
