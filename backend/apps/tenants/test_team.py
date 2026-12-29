"""A equipe da loja.

Quase tudo aqui é sobre não deixar a loja num estado de que não dá para sair:
sem dono, ou com alguém que se rebaixou sozinho e não tem como voltar.
"""
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from apps.tenants.models import Tenant, TenantMembership


class TeamTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.tenant = Tenant.objects.create(name="Loja Equipe", slug="loja-equipe",
                                            status=Tenant.Status.ACTIVE)
        self.owner = User.objects.create_user(username="dona@example.invalid",
                                              email="dona@example.invalid")
        self.admin = User.objects.create_user(username="admin@example.invalid",
                                              email="admin@example.invalid")
        self.outsider = User.objects.create_user(username="fora@example.invalid",
                                                 email="fora@example.invalid")
        self.m_owner = TenantMembership.objects.create(
            tenant=self.tenant, user=self.owner, role=TenantMembership.Role.OWNER)
        self.m_admin = TenantMembership.objects.create(
            tenant=self.tenant, user=self.admin, role=TenantMembership.Role.ADMIN)
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        self.url = reverse("tenant-team", args=[self.tenant.pk])

    def member_url(self, membership):
        return reverse("tenant-team-member", args=[self.tenant.pk, membership.pk])

    def test_the_team_is_listed_with_roles(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual({m["role"] for m in response.data["members"]}, {"owner", "admin"})
        self.assertTrue(response.data["can_manage"])

    def test_the_screen_is_told_there_is_no_email_invite(self):
        """Fingir que manda convite deixaria a pessoa esperando e-mail que não vem."""
        self.assertFalse(self.client.get(self.url).data["invites_by_email"])

    def test_adding_someone_who_already_has_an_account(self):
        response = self.client.post(self.url, {"email": "FORA@example.invalid",
                                               "role": "analyst"}, format="json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["member"]["role"], "analyst")

    def test_adding_someone_without_an_account_says_what_to_do(self):
        response = self.client.post(self.url, {"email": "ninguem@example.invalid",
                                               "role": "analyst"}, format="json")
        self.assertEqual(response.status_code, 404)
        self.assertIn("criar a conta", response.data["detail"])

    def test_adding_the_same_person_twice_is_refused(self):
        self.assertEqual(self.client.post(self.url, {"email": "admin@example.invalid",
                                                     "role": "analyst"},
                                          format="json").status_code, 409)

    def test_nobody_changes_their_own_access(self):
        """Senão a dona vira analista sem querer e não tem como voltar."""
        response = self.client.patch(self.member_url(self.m_owner), {"role": "analyst"},
                                     format="json")
        self.assertEqual(response.status_code, 409)
        self.m_owner.refresh_from_db()
        self.assertEqual(self.m_owner.role, TenantMembership.Role.OWNER)

    def test_the_store_never_runs_out_of_owners(self):
        self.client.force_authenticate(self.admin)
        response = self.client.patch(self.member_url(self.m_owner), {"role": "admin"},
                                     format="json")
        self.assertEqual(response.status_code, 409)
        self.assertIn("sem dono", response.data["detail"])
        self.assertEqual(self.client.delete(self.member_url(self.m_owner)).status_code, 409)

    def test_a_second_owner_makes_the_first_removable(self):
        second = TenantMembership.objects.create(
            tenant=self.tenant,
            user=get_user_model().objects.create_user(username="dono2@example.invalid"),
            role=TenantMembership.Role.OWNER)
        self.client.force_authenticate(second.user)
        self.assertEqual(self.client.delete(self.member_url(self.m_owner)).status_code, 204)

    def test_an_analyst_cannot_touch_the_team(self):
        analyst_user = get_user_model().objects.create_user(username="ana@example.invalid")
        TenantMembership.objects.create(tenant=self.tenant, user=analyst_user,
                                        role=TenantMembership.Role.ANALYST)
        self.client.force_authenticate(analyst_user)
        self.assertEqual(self.client.get(self.url).status_code, 200)          # ver pode
        self.assertEqual(self.client.post(self.url, {"email": "fora@example.invalid",
                                                     "role": "analyst"},
                                          format="json").status_code, 403)
        self.assertEqual(self.client.delete(self.member_url(self.m_admin)).status_code, 403)

    def test_someone_from_another_store_sees_nothing(self):
        self.client.force_authenticate(self.outsider)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.delete(self.member_url(self.m_admin)).status_code, 404)

    def test_unknown_role_and_unknown_field_are_refused(self):
        self.assertEqual(self.client.post(self.url, {"email": "fora@example.invalid",
                                                     "role": "superuser"},
                                          format="json").status_code, 400)
        self.assertEqual(self.client.patch(self.member_url(self.m_admin),
                                           {"role": "admin", "is_superuser": True},
                                           format="json").status_code, 400)
