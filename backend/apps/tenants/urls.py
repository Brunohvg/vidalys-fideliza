from django.urls import path

from .team_views import TeamMemberView, TeamView
from .views import MyTenantsView
from .settings_views import TenantAddressView, TenantSettingsView

urlpatterns = [
    path("me/tenants/", MyTenantsView.as_view(), name="my-tenants"),
    path("tenants/<uuid:tenant_id>/team/", TeamView.as_view(), name="tenant-team"),
    path("tenants/<uuid:tenant_id>/team/<uuid:membership_id>/", TeamMemberView.as_view(),
         name="tenant-team-member"),
    path("tenants/<uuid:tenant_id>/settings/", TenantSettingsView.as_view(),
         name="tenant-settings"),
    path("tenants/<uuid:tenant_id>/settings/address/", TenantAddressView.as_view(),
         name="tenant-club-address"),
]
