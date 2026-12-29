"""As duas rotas que a vitrine consome.

O risco aqui não é cálculo: é vazamento. São as únicas rotas que respondem para
outro domínio, então a maior parte destes testes é sobre o que elas NÃO contam.
"""
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.billing.models import Plan, Subscription
from apps.sales.models import CounterPilot, ProgramMode
from apps.sales.policy import COMMERCIAL
from apps.sales.test_online_redemption import FLAGS, StoreFixture
from apps.tenants.models import Tenant


@override_settings(**FLAGS)
class StorefrontProgramTests(StoreFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.program_url = reverse("storefront-program", args=["555"])
        self.earning_url = reverse("storefront-earning", args=["555"])

    def test_storefront_learns_the_rules_without_asking_who_is_shopping(self):
        response = self.client.get(self.program_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["store_name"], "Loja Online")
        self.assertEqual(response.data["club_url"], "/clube/loja-online")
        self.assertEqual(response.data["giftback"]["percent_bps"], 1000)
        self.assertTrue(response.data["earning_open"])

    def test_the_answer_carries_nothing_about_any_person(self):
        body = self.client.get(self.program_url).content.decode().casefold()
        for leak in ("ana", "@example", "participant", "wallet", "saldo",
                     str(self.tenant.pk), str(self.ana.pk)):
            self.assertNotIn(leak.casefold(), body, leak)

    def test_open_to_any_origin_but_never_with_credentials(self):
        response = self.client.get(self.program_url)
        self.assertEqual(response["Access-Control-Allow-Origin"], "*")
        # A combinação perigosa é origem aberta COM credencial.
        self.assertNotIn("Access-Control-Allow-Credentials", response)
        self.assertIn("public", response["Cache-Control"])

    def test_the_minimum_is_for_spending_not_for_earning(self):
        """Trocar os dois de lugar seria mentira na tela de quem está comprando."""
        gift = self.client.get(self.program_url).data["giftback"]
        self.assertEqual(gift["spend_min_order_cents"], 8000)
        # Uma compra abaixo do mínimo de GASTO ainda ganha crédito.
        earning = self.client.get(self.earning_url, {"amount_cents": "5000"})
        self.assertEqual(earning.data["earns"], 500)

    def test_unknown_store_says_nothing_about_which_stores_exist(self):
        response = self.client.get(reverse("storefront-program", args=["999999"]))
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.data["detail"], "Loja sem clube.")

    def test_a_paused_store_is_not_offered_on_the_storefront(self):
        CounterPilot.objects.filter(tenant=self.tenant).update(active=False)
        self.assertFalse(self.client.get(self.program_url).data["earning_open"])

    def test_a_draft_store_is_not_on_the_storefront_at_all(self):
        Tenant.objects.filter(pk=self.tenant.pk).update(status=Tenant.Status.DRAFT)
        self.assertEqual(self.client.get(self.program_url).status_code, 404)


@override_settings(**FLAGS)
class StorefrontEarningTests(StoreFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.url = reverse("storefront-earning", args=["555"])

    def earns(self, cents):
        return self.client.get(self.url, {"amount_cents": str(cents)}).data

    def test_the_promise_matches_the_function_that_actually_credits(self):
        from apps.sales.pilot import points_for
        for cents in (1000, 9900, 50_000, 123_456):
            expected, _ = points_for(self.tenant.pk, cents)
            self.assertEqual(self.earns(cents)["earns"], expected, cents)

    def test_the_store_cap_is_told_instead_of_hidden(self):
        answer = self.earns(1_000_000)          # 10% daria R$ 1.000; o teto é R$ 20
        self.assertEqual(answer["earns"], 2000)
        self.assertTrue(answer["at_store_cap"])

    def test_below_the_cap_nothing_claims_a_cap(self):
        answer = self.earns(10_000)             # 10% de R$ 100 = R$ 10, abaixo do teto
        self.assertEqual(answer["earns"], 1000)
        self.assertFalse(answer["at_store_cap"])

    def test_the_pilot_ceiling_is_never_shown_as_the_store_cap(self):
        """O teto interno do piloto é contenção nossa, não promessa da loja.

        `points_for` devolve um sinal de "o teto do piloto cortou". Esse sinal
        não pode virar "você chegou no máximo desta loja" na tela de quem está
        comprando: são coisas diferentes, e numa compra grande ele vem falso
        justamente quando o teto da loja é que cortou.
        """
        CounterPilot.objects.filter(tenant=self.tenant).update(per_sale_cap_points=300)
        answer = self.earns(10_000)             # 10% daria R$ 10; o piloto corta em R$ 3
        self.assertEqual(answer["earns"], 300)
        self.assertFalse(answer["at_store_cap"])
        self.assertNotIn("capped", answer)

    def test_empty_cart_earns_nothing_without_an_error(self):
        answer = self.earns(0)
        self.assertEqual(answer["earns"], 0)
        self.assertTrue(answer["earning_open"])

    def test_points_mode_never_says_reais(self):
        ProgramMode.objects.filter(tenant=self.tenant).update(mode=ProgramMode.Mode.POINTS)
        self.assertEqual(self.earns(10_000)["unit"], "points")

    def test_giftback_mode_says_cents(self):
        self.assertEqual(self.earns(10_000)["unit"], "cents")

    def test_a_late_store_promises_nothing_but_still_points_to_the_club(self):
        """Loja em atraso para de conceder. A vitrine não pode prometer cashback.

        Mas o link do clube fica: quem já ganhou continua podendo consultar e
        usar o que tem. Ver a regra em billing/access.py.
        """
        plan = Plan.objects.get(code="pro")          # semeado pela migração 0002
        Subscription.objects.create(tenant=self.tenant, plan=plan,
                                    state=Subscription.State.PAST_DUE)
        answer = self.earns(10_000)
        self.assertEqual(answer["earns"], 0)
        self.assertFalse(answer["earning_open"])
        program = self.client.get(reverse("storefront-program", args=["555"])).data
        self.assertEqual(program["club_url"], "/clube/loja-online")
        self.assertFalse(program["earning_open"])

    def test_garbage_amount_is_refused_instead_of_guessed(self):
        for raw in ("", "abc", "-100", "1e5", "10.50", "9" * 10, "١٢٣"):
            response = self.client.get(self.url, {"amount_cents": raw})
            self.assertEqual(response.status_code, 400, raw)

    def test_commercial_store_missing_a_requirement_promises_nothing(self):
        CounterPilot.objects.filter(tenant=self.tenant).update(
            operation_mode=COMMERCIAL, commercial_at=None)
        self.assertFalse(self.earns(10_000)["earning_open"])

    def test_the_route_ignores_a_logged_in_session(self):
        """A rota não lê sessão: a resposta é a mesma para qualquer um."""
        anonymous = self.earns(10_000)
        self.client.force_login(self.owner)
        self.assertEqual(self.earns(10_000), anonymous)
