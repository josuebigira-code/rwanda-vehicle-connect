from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("login/", views.login_view, name="login"),
    path("login/2fa/", views.two_factor_verify, name="two_factor_verify"),
    path("security/2fa/", views.two_factor_setup, name="two_factor_setup"),
    path("logout/", views.AccountLogoutView.as_view(), name="logout"),
    path("register/", views.register_choice, name="register"),
    path("register/customer/", views.register_customer, name="register_customer"),
    path("register/provider/", views.register_provider, name="register_provider"),
    path("profile/", views.profile_view, name="profile"),
    path("identity/", views.identity_verification, name="identity_verification"),
    path("password/change/", views.AccountPasswordChangeView.as_view(), name="password_change"),
    path("password/change/done/", views.AccountPasswordChangeDoneView.as_view(), name="password_change_done"),
    path("password/reset/", views.AccountPasswordResetView.as_view(), name="password_reset"),
    path("password/reset/done/", views.AccountPasswordResetDoneView.as_view(), name="password_reset_done"),
    path("password/reset/<uidb64>/<token>/", views.AccountPasswordResetConfirmView.as_view(), name="password_reset_confirm"),
    path("password/reset/complete/", views.AccountPasswordResetCompleteView.as_view(), name="password_reset_complete"),
]
