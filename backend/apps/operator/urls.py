from django.urls import path

from .views import (OperatorPlansView, OperatorStoreOperationView, OperatorStoresView,
                    OperatorStoreSubscriptionView, OperatorStoreView)

urlpatterns = [
    path("operator/stores/", OperatorStoresView.as_view(), name="operator-stores"),
    path("operator/plans/", OperatorPlansView.as_view(), name="operator-plans"),
    path("operator/stores/<slug:slug>/", OperatorStoreView.as_view(), name="operator-store"),
    path("operator/stores/<slug:slug>/operation/", OperatorStoreOperationView.as_view(),
         name="operator-store-operation"),
    path("operator/stores/<slug:slug>/subscription/", OperatorStoreSubscriptionView.as_view(),
         name="operator-store-subscription"),
]
