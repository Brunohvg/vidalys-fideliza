"""O convite configurável da vitrine.

Dois riscos aqui: o lojista desligado ter coisa aparecendo na loja dele, e o
texto do lojista virar HTML ou CSS injetado na vitrine. O resto é detalhe.
"""
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from apps.sales.models import StorefrontPromo
from apps.sales.test_online_redemption import FLAGS, StoreFixture
from apps.tenants.models import TenantMembership


@override_settings(**FLAGS)
class StorefrontPromoTests(StoreFixture, TestCase):
    def setUp(self):
        super().setUp()
        TenantMembership.objects.create(tenant=self.tenant, user=self.owner,
                                        role=TenantMembership.Role.OWNER)
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        self.url = reverse("storefront-promo", args=[self.tenant.pk])
        self.public = reverse("storefront-program", args=["555"])

    def test_it_is_born_switched_off(self):
        """Vitrine é a loja da pessoa. Nada aparece lá sem ela ligar."""
        self.assertFalse(self.client.get(self.url).data["promo"]["enabled"])
        self.assertFalse(self.client.get(self.public).data["promo"]["enabled"])

    def test_the_merchant_turns_it_on_and_the_storefront_sees_it(self):
        response = self.client.put(self.url, {"enabled": True, "layout": "card",
                                              "headline": "Entre no clube"}, format="json")
        self.assertEqual(response.status_code, 200)
        promo = self.client.get(self.public).data["promo"]
        self.assertTrue(promo["enabled"])
        self.assertEqual(promo["layout"], "card")
        self.assertEqual(promo["headline"], "Entre no clube")

    def test_empty_text_is_allowed_because_the_default_sentence_uses_the_real_rule(self):
        self.client.put(self.url, {"enabled": True}, format="json")
        promo = self.client.get(self.public).data["promo"]
        self.assertTrue(promo["enabled"])
        self.assertEqual(promo["headline"], "")

    def test_a_colour_that_is_not_a_hex_is_refused(self):
        """A cor entra em CSS. Qualquer coisa fora de hexadecimal puro é recusada."""
        for bad in ("red", "#FFF", "javascript:alert(1)", "#6A3DF0;}body{display:none",
                    "url(https://exemplo.invalido/x)"):
            response = self.client.put(self.url, {"accent": bad}, format="json")
            self.assertEqual(response.status_code, 400, bad)
        self.assertFalse(StorefrontPromo.objects.filter(tenant=self.tenant).exists())

    def test_a_valid_colour_passes(self):
        self.assertEqual(self.client.put(self.url, {"accent": "#1263FF"},
                                         format="json").status_code, 200)

    def test_text_longer_than_the_field_is_refused_instead_of_truncated(self):
        response = self.client.put(self.url, {"headline": "x" * 200}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_unknown_layout_trigger_and_field_are_refused(self):
        self.assertEqual(self.client.put(self.url, {"layout": "interstitial"},
                                         format="json").status_code, 400)
        self.assertEqual(self.client.put(self.url, {"trigger": "exit_intent"},
                                         format="json").status_code, 400)
        self.assertEqual(self.client.put(self.url, {"z_index": 99999},
                                         format="json").status_code, 400)

    def test_delay_and_frequency_have_a_ceiling(self):
        self.assertEqual(self.client.put(self.url, {"delay_seconds": 600},
                                         format="json").status_code, 400)
        self.assertEqual(self.client.put(self.url, {"frequency_days": 365},
                                         format="json").status_code, 400)

    def test_an_analyst_cannot_change_the_storefront(self):
        analyst = get_user_model().objects.create_user(username="analista")
        TenantMembership.objects.create(tenant=self.tenant, user=analyst,
                                        role=TenantMembership.Role.ANALYST)
        self.client.force_authenticate(analyst)
        self.assertEqual(self.client.put(self.url, {"enabled": True},
                                         format="json").status_code, 403)
        self.assertEqual(self.client.get(self.url).status_code, 200)   # ver pode

    def test_someone_from_another_store_sees_nothing(self):
        self.client.force_authenticate(get_user_model().objects.create_user(username="de-fora"))
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.put(self.url, {"enabled": True},
                                         format="json").status_code, 404)

    def test_the_public_route_still_carries_nothing_about_any_person(self):
        self.client.put(self.url, {"enabled": True, "headline": "Clube"}, format="json")
        body = self.client.get(self.public).content.decode().casefold()
        for leak in ("ana", "@example", str(self.ana.pk), "updated_by"):
            self.assertNotIn(leak.casefold(), body, leak)
