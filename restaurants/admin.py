from django.contrib import admin

# Register your models here.
from .models import Restaurant


@admin.register(Restaurant)
class RestaurantAdmin(admin.ModelAdmin):
    list_display = ("name", "category_main", "category_detail", "rating", "review_count")
    list_filter = ("category_main",)
    search_fields = ("name", "road_address")