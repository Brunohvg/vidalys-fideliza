from django.urls import path

from .views import (OperatorBackofficeView, OperatorPlansView, OperatorPlanPublishView,
                    OperatorPlanView, OperatorRegistrationActionView,
                    OperatorStoreOperationView, OperatorStoresView,
                    OperatorStoreSubscriptionView, OperatorStoreView)

urlpatterns = [
    path("operator/stores/", OperatorStoresView.as_view(), name="operator-stores"),
    path("operator/backoffice/", OperatorBackofficeView.as_view(), name="operator-backoffice"),
    path("operator/registrations/<uuid:pk>/", OperatorRegistrationActionView.as_view(),
         name="operator-registration"),
    path("operator/plans/", OperatorPlansView.as_view(), name="operator-plans"),
    path("operator/plans/<slug:code>/", OperatorPlanView.as_view(), name="operator-plan"),
    path("operator/plans/<slug:code>/publish/", OperatorPlanPublishView.as_view(),
         name="operator-plan-publish"),
    path("operator/stores/<slug:slug>/", OperatorStoreView.as_view(), name="operator-store"),
    path("operator/stores/<slug:slug>/operation/", OperatorStoreOperationView.as_view(),
         name="operator-store-operation"),
    path("operator/stores/<slug:slug>/subscription/", OperatorStoreSubscriptionView.as_view(),
         name="operator-store-subscription"),
]
