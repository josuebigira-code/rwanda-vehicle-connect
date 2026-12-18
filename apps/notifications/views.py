from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST
from django.views.generic import ListView

from .forms import NotificationPreferenceForm
from .models import Notification
from .services import get_preferences, mark_all_read, mark_read, unread_count


class NotificationListView(LoginRequiredMixin, ListView):
    template_name = "notifications/list.html"
    context_object_name = "notifications"
    paginate_by = 20

    def get_queryset(self):
        return Notification.objects.filter(user=self.request.user)


@login_required
@require_POST
def notification_open(request, pk):
    """Mark a notification as read and go to its target."""
    notification = get_object_or_404(Notification, pk=pk, user=request.user)
    if not notification.is_read:
        notification.is_read = True
        from django.utils import timezone

        notification.read_at = timezone.now()
        notification.save(update_fields=["is_read", "read_at", "updated_at"])
    return redirect(notification.url or reverse("notifications:list"))


@login_required
@require_POST
def notification_mark_read(request, pk):
    notification = get_object_or_404(Notification, pk=pk, user=request.user)
    mark_read(notification)
    if request.headers.get("HX-Request"):
        return render(request, "notifications/partials/item.html", {"notification": notification})
    return redirect("notifications:list")


@login_required
@require_POST
def notification_mark_all_read(request):
    mark_all_read(request.user)
    if request.headers.get("HX-Request"):
        return redirect("notifications:list")
    return redirect("notifications:list")


@login_required
def unread_badge(request):
    """HTMX polling target for the navbar bell counter."""
    return render(request, "notifications/partials/badge.html", {"unread_notifications": unread_count(request.user)})


@login_required
def preferences(request):
    prefs = get_preferences(request.user)
    form = NotificationPreferenceForm(request.POST or None, instance=prefs)
    if request.method == "POST" and form.is_valid():
        form.save()
        from django.contrib import messages

        messages.success(request, "Notification preferences saved.")
        return redirect("notifications:preferences")
    return render(request, "notifications/preferences.html", {"form": form})
