from django.contrib import admin

from .models import Rating, Review


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ("provider", "author", "rating", "vehicle", "is_published", "created_at")
    list_filter = ("rating", "is_published")
    search_fields = ("provider__business_name", "author__email", "comment")


@admin.register(Rating)
class RatingAdmin(admin.ModelAdmin):
    list_display = ("provider", "vehicle", "average", "count", "updated_at")
