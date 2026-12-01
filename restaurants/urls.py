from django.urls import path

from . import views

app_name = "restaurants"

urlpatterns = [
    path("", views.restaurant_list, name="list"),
    path("restaurants/<int:pk>/", views.restaurant_detail, name="detail"),
    path("restaurants/<int:pk>/review/", views.review_save, name="review_save"),
    path("restaurants/<int:pk>/review/delete/", views.review_delete, name="review_delete"),
    path("restaurants/<int:pk>/favorite/", views.favorite_toggle, name="favorite_toggle"),
    path("favorites/", views.favorite_list, name="favorites"),
    path("random/", views.random_pick, name="random"),
]
