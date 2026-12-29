from django.urls import path

from .views import BillingChooseView, BillingPayView, BillingPlansView
from .webhook_views import MercadoPagoWebhookView

urlpatterns = [
    path("tenants/<uuid:tenant_id>/billing/plans/", BillingPlansView.as_view(),
         name="billing-plans"),
    path("tenants/<uuid:tenant_id>/billing/choose/", BillingChooseView.as_view(),
         name="billing-choose"),
    path("tenants/<uuid:tenant_id>/billing/pay/", BillingPayView.as_view(),
         name="billing-pay"),
    # Pública por natureza: quem chama é o Mercado Pago. A defesa é a
    # assinatura HMAC conferida dentro da view, não a autenticação.
    path("billing/mercadopago/webhook/", MercadoPagoWebhookView.as_view(),
         name="billing-mercadopago-webhook"),
]
