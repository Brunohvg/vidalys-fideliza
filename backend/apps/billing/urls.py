from django.urls import path

from .views import BillingChooseView, BillingPlansView

urlpatterns = [
    path("tenants/<uuid:tenant_id>/billing/plans/", BillingPlansView.as_view(),
         name="billing-plans"),
    path("tenants/<uuid:tenant_id>/billing/choose/", BillingChooseView.as_view(),
         name="billing-choose"),
]
