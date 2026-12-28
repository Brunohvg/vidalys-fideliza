"""Cadastro de faixas do nível VIP pelo painel.

O motor de nível existia sem porta de entrada. Estes testes cobrem a porta:
quem pode abrir, o que ela aceita e o que ela recusa.
"""
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from apps.tenants.models import Tenant, TenantMembership
from .models import ClubTier


@override_settings(SECURE_SSL_REDIRECT=False)
class ClubTierViewTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.owner = User.objects.create_user(username="faixa-owner")
        self.analyst = User.objects.create_user(username="faixa-analyst")
        self.tenant = Tenant.objects.create(name="Loja Faixa", slug="faixa-qa",
                                            platform="independent", status=Tenant.Status.ACTIVE)
        TenantMembership.objects.create(user=self.owner, tenant=self.tenant,
                                        role=TenantMembership.Role.OWNER)
        TenantMembership.objects.create(user=self.analyst, tenant=self.tenant,
                                        role=TenantMembership.Role.ANALYST)
        self.client = self._client(self.owner)

    def _client(self, user):
        client = APIClient(enforce_csrf_checks=True)
        client.force_login(user)
        client.get(reverse("auth-session"))
        return client

    def _post(self, payload, client=None):
        client = client or self.client
        client.get(reverse("auth-session"))
        return client.post(reverse("club-tiers", kwargs={"tenant_id": self.tenant.id}),
                           payload, format="json",
                           HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value)

    def _write(self, method, tier_id, payload=None):
        self.client.get(reverse("auth-session"))
        url = reverse("club-tier-detail",
                      kwargs={"tenant_id": self.tenant.id, "tier_id": tier_id})
        kwargs = {"format": "json", "HTTP_X_CSRFTOKEN": self.client.cookies["csrftoken"].value}
        if method == "patch":
            return self.client.patch(url, payload, **kwargs)
        return self.client.delete(url, **kwargs)

    def _tier(self, name, minimum, bps=10_000):
        return {"name": name, "minimum_spend_cents": minimum, "multiplier_bps": bps}

    # ---------- caminho feliz ----------

    def test_owner_creates_and_lists_tiers_in_order(self):
        self.assertEqual(self._post(self._tier("Ouro", 50_000, 15_000)).status_code, 201)
        created = self._post(self._tier("Prata", 0, 10_000))
        self.assertEqual(created.status_code, 201)
        # A escada volta ordenada pelo gasto, não pela ordem de cadastro.
        self.assertEqual([t["name"] for t in created.data["items"]], ["Prata", "Ouro"])
        self.assertTrue(created.data["has_entry_tier"])
        # Cadastrar faixa não emite saldo.
        self.assertTrue(created.data["grants_no_balance"])

    def test_without_an_entry_tier_the_panel_is_told(self):
        """Sem faixa em zero quem gasta pouco fica sem nível, e isso precisa aparecer."""
        created = self._post(self._tier("Ouro", 50_000, 15_000))
        self.assertFalse(created.data["has_entry_tier"])

    def test_edit_and_remove(self):
        tier_id = self._post(self._tier("Prata", 0)).data["tier"]["id"]
        edited = self._write("patch", tier_id, self._tier("Bronze", 0, 12_000))
        self.assertEqual(edited.status_code, 200)
        self.assertEqual(edited.data["tier"]["name"], "Bronze")
        self.assertEqual(edited.data["tier"]["multiplier_bps"], 12_000)
        self.assertEqual(self._write("delete", tier_id).status_code, 200)
        self.assertFalse(ClubTier.objects.filter(pk=tier_id).exists())

    # ---------- o que a porta recusa ----------

    def test_analyst_cannot_manage_tiers(self):
        self.assertEqual(self._post(self._tier("Prata", 0), client=self._client(self.analyst)).status_code, 403)

    def test_rejects_multiplier_outside_one_to_three_times(self):
        for bps in (9_999, 30_001, 0, -10_000):
            with self.subTest(bps=bps):
                response = self._post(self._tier("Prata", 0, bps))
                self.assertEqual(response.status_code, 400)
                self.assertIn("1x a 3x", response.data["detail"])

    def test_rejects_bad_name_and_spend(self):
        self.assertEqual(self._post(self._tier("   ", 0)).status_code, 400)
        self.assertEqual(self._post(self._tier("x" * 41, 0)).status_code, 400)
        self.assertEqual(self._post(self._tier("Prata", -1)).status_code, 400)
        self.assertEqual(self._post({"name": "Prata"}).status_code, 400)

    def test_two_tiers_cannot_share_a_threshold(self):
        self.assertEqual(self._post(self._tier("Prata", 10_000)).status_code, 201)
        clash = self._post(self._tier("Ouro", 10_000))
        self.assertEqual(clash.status_code, 409)
        self.assertIn("gasto mínimo", clash.data["detail"])

    def test_tier_limit_protects_the_ladder_from_becoming_a_list(self):
        for i in range(6):
            self.assertEqual(self._post(self._tier(f"N{i}", i * 1_000)).status_code, 201)
        self.assertEqual(self._post(self._tier("Demais", 99_000)).status_code, 409)

    def test_other_tenant_cannot_touch_these_tiers(self):
        other = Tenant.objects.create(name="Outra", slug="faixa-outra",
                                      platform="independent", status=Tenant.Status.ACTIVE)
        TenantMembership.objects.create(user=self.owner, tenant=other,
                                        role=TenantMembership.Role.OWNER)
        tier_id = self._post(self._tier("Prata", 0)).data["tier"]["id"]
        self.client.get(reverse("auth-session"))
        response = self.client.delete(
            reverse("club-tier-detail", kwargs={"tenant_id": other.id, "tier_id": tier_id}),
            HTTP_X_CSRFTOKEN=self.client.cookies["csrftoken"].value,
        )
        self.assertEqual(response.status_code, 404)
        self.assertTrue(ClubTier.objects.filter(pk=tier_id).exists())
