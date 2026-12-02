from django.contrib import admin

from .models import Favorite, Restaurant, Review, ReviewTag


@admin.register(Restaurant)
class RestaurantAdmin(admin.ModelAdmin):
    list_display = ("name", "category_main", "road_address", "is_open", "is_excellent", "is_centennial", "licensed_on", "kakao_place_id")
    list_filter = ("is_open", "is_excellent", "is_centennial", "category_main")
    search_fields = ("name", "road_address", "license_no")


class ReviewTagInline(admin.TabularInline):
    model = ReviewTag
    extra = 0


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    inlines = [ReviewTagInline]
    list_display = ("restaurant", "user", "rating", "created_at")
    list_filter = ("rating",)
    search_fields = ("restaurant__name", "user__nickname", "content")
    raw_id_fields = ("restaurant", "user")


@admin.register(Favorite)
class FavoriteAdmin(admin.ModelAdmin):
    list_display = ("user", "restaurant", "created_at")
    search_fields = ("restaurant__name", "user__nickname")
    raw_id_fields = ("restaurant", "user")
