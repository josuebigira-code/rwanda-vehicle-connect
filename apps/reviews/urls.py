from django.urls import path

from . import views

app_name = "reviews"

urlpatterns = [
    path("rental/<str:reference>/", views.review_rental, name="rental"),
    path("trip/<str:reference>/", views.review_passenger, name="passenger"),
    path("<int:pk>/reply/", views.reply_review, name="reply"),
]
