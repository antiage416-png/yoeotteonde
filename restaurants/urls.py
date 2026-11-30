from django.urls import path

from . import views

app_name = "restaurants"

urlpatterns = [
    path("", views.restaurant_list, name="list"),
    path("restaurants/<int:pk>/", views.restaurant_detail, name="detail"),
    path("restaurants/<int:pk>/review/", views.review_save, name="review_save"),
    path("restaurants/<int:pk>/review/delete/", views.review_delete, name="review_delete"),
]
