"""Instalar pela loja de aplicativos da Nuvemshop: chega só com `code`.

O `code` prova acesso de administrador à loja da Nuvemshop, não quem está no
navegador. Então a loja nasce em rascunho, sem dono, e só vira de alguém quando
essa pessoa entra e reivindica a instalação.
"""
import os
from datetime import timedelta
from unittest.mock import patch

from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.tenants.models import Tenant, TenantMembership
from .models import NuvemshopInstallation, NuvemshopInstallClaim
from .provider import OAuthExchangeError
from .security import decrypt_token, digest

CALLBACK = "/api/v1/oauth/nuvemshop/callback/"


@override_settings(SECURE_SSL_REDIRECT=False, ALLOWED_HOSTS=["testserver", "*"])
class AppStoreInstallTests(TestCase):
    def setUp(self):
        self.cipher_key = Fernet.generate_key().decode()
        env = patch.dict(os.environ, {
            "NUVEMSHOP_CLIENT_ID": "12345",
            "NUVEMSHOP_CLIENT_SECRET": "synthetic-client-secret",
            "NUVEMSHOP_TOKEN_KEYS": self.cipher_key,
            "NUVEMSHOP_OAUTH_CALLBACK_URL": "https://testserver" + CALLBACK,
            "NUVEMSHOP_API_USER_AGENT": "Fideliza QA (qa@example.invalid)",
        })
        env.start(); self.addCleanup(env.stop)
        self.merchant = get_user_model().objects.create_user(username="lojista-novo")

    def install(self, store_id="777", scope="read_products,read_orders"):
        with patch("apps.nuvemshop.app_install.exchange_code", return_value={
                "access_token": "token-da-loja", "store_id": store_id, "scope": scope}):
            return Client().get(CALLBACK, {"code": "codigo-da-nuvemshop"}, secure=True)

    def claim_token(self, response):
        self.assertEqual(response.status_code, 303)
        self.assertIn("/instalar?reivindicacao=", response["Location"])
        return response["Location"].split("reivindicacao=", 1)[1]

    # ---------- a instalação em si ----------

    def test_install_creates_a_draft_store_with_no_owner(self):
        token = self.claim_token(self.install())
        tenant = Tenant.objects.get(external_store_id="777")
        self.assertEqual(tenant.status, Tenant.Status.DRAFT)      # ninguém é dono ainda
        self.assertEqual(tenant.platform, "nuvemshop")
        self.assertFalse(TenantMembership.objects.filter(tenant=tenant).exists())
        claim = NuvemshopInstallClaim.objects.get(tenant=tenant)
        self.assertEqual(claim.token_digest, digest(token))        # só o digest fica no banco
        self.assertTrue(claim.open_now())

    def test_install_keeps_the_store_token_encrypted(self):
        self.install()
        installed = NuvemshopInstallation.objects.get(store_id="777")
        self.assertNotIn("token-da-loja", installed.token_ciphertext)
        self.assertEqual(decrypt_token(installed.token_ciphertext, self.cipher_key), "token-da-loja")
        self.assertIsNone(installed.connected_by)

    def test_callback_without_code_does_not_create_anything(self):
        out = Client().get(CALLBACK, secure=True)
        self.assertEqual(out.status_code, 303)
        self.assertIn("/instalar?resultado=failed", out["Location"])
        self.assertFalse(Tenant.objects.exists())

    def test_exchange_refused_creates_nothing(self):
        with patch("apps.nuvemshop.app_install.exchange_code",
                   side_effect=OAuthExchangeError("Permissões além do aprovado")):
            out = Client().get(CALLBACK, {"code": "codigo"}, secure=True)
        self.assertIn("/instalar?resultado=scopes", out["Location"])
        self.assertFalse(Tenant.objects.exists())

    def test_redirect_never_carries_the_code(self):
        out = self.install()
        self.assertNotIn("codigo-da-nuvemshop", out["Location"])
        self.assertEqual(out["Referrer-Policy"], "no-referrer")

    # ---------- assumir a loja ----------

    def api(self, user=None):
        client = APIClient()
        if user:
            client.force_authenticate(user)
        return client

    def test_claim_binds_the_store_to_whoever_is_signed_in(self):
        token = self.claim_token(self.install())
        out = self.api(self.merchant).post(reverse("nuvemshop-install-claim"),
                                           {"token": token, "store_name": "Bibelô"}, format="json")
        self.assertEqual(out.status_code, 201, out.data)
        tenant = Tenant.objects.get(external_store_id="777")
        self.assertEqual((tenant.status, tenant.name), (Tenant.Status.ACTIVE, "Bibelô"))
        self.assertEqual(TenantMembership.objects.get(tenant=tenant).role, TenantMembership.Role.OWNER)
        self.assertEqual(NuvemshopInstallation.objects.get(tenant=tenant).connected_by, self.merchant)

    def test_claim_requires_a_session(self):
        token = self.claim_token(self.install())
        out = self.api().post(reverse("nuvemshop-install-claim"), {"token": token}, format="json")
        self.assertIn(out.status_code, (401, 403))
        self.assertEqual(Tenant.objects.get(external_store_id="777").status, Tenant.Status.DRAFT)

    def test_claim_works_once(self):
        token = self.claim_token(self.install())
        self.assertEqual(self.api(self.merchant).post(reverse("nuvemshop-install-claim"),
                                                      {"token": token}, format="json").status_code, 201)
        other = get_user_model().objects.create_user(username="oportunista")
        out = self.api(other).post(reverse("nuvemshop-install-claim"), {"token": token}, format="json")
        self.assertEqual(out.status_code, 409)
        self.assertEqual(TenantMembership.objects.filter(tenant__external_store_id="777").count(), 1)

    def test_expired_link_tells_how_to_get_another(self):
        token = self.claim_token(self.install())
        NuvemshopInstallClaim.objects.update(expires_at=timezone.now() - timedelta(minutes=1))
        out = self.api(self.merchant).post(reverse("nuvemshop-install-claim"),
                                           {"token": token}, format="json")
        self.assertEqual(out.status_code, 409)
        self.assertIn("Reinstale", out.data["detail"])

    def test_wrong_token_says_nothing_about_the_store(self):
        self.install()
        out = self.api(self.merchant).post(reverse("nuvemshop-install-claim"),
                                           {"token": "x" * 40}, format="json")
        self.assertEqual(out.status_code, 409)
        self.assertEqual(out.data["detail"], "Link de instalação inválido.")
        self.assertEqual(Tenant.objects.get(external_store_id="777").status, Tenant.Status.DRAFT)

    def test_extra_fields_are_refused(self):
        token = self.claim_token(self.install())
        out = self.api(self.merchant).post(reverse("nuvemshop-install-claim"),
                                           {"token": token, "role": "owner"}, format="json")
        self.assertEqual(out.status_code, 400)

    # ---------- reinstalação ----------

    def test_reinstall_of_a_claimed_store_only_refreshes_the_token(self):
        token = self.claim_token(self.install())
        self.api(self.merchant).post(reverse("nuvemshop-install-claim"), {"token": token}, format="json")
        with patch("apps.nuvemshop.app_install.exchange_code", return_value={
                "access_token": "token-novo", "store_id": "777", "scope": "read_products"}):
            out = Client().get(CALLBACK, {"code": "outro-codigo"}, secure=True)
        self.assertIn("/instalar?resultado=known", out["Location"])   # dono não muda
        installed = NuvemshopInstallation.objects.get(store_id="777")
        self.assertEqual(decrypt_token(installed.token_ciphertext, self.cipher_key), "token-novo")
        self.assertEqual(Tenant.objects.filter(external_store_id="777").count(), 1)

    def test_reinstall_before_anyone_claimed_gives_a_fresh_link(self):
        first = self.claim_token(self.install())
        second = self.claim_token(self.install())
        self.assertNotEqual(first, second)
        self.assertEqual(NuvemshopInstallClaim.objects.count(), 1)    # o antigo deixa de valer
        self.assertEqual(Tenant.objects.filter(external_store_id="777").count(), 1)
