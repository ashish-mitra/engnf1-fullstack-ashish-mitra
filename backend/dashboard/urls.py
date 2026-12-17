from django.urls import path

from .views import TicketStatsView

urlpatterns = [
    path(
        "stats",
        TicketStatsView.as_view(),
        name="ticket-stats"
    ),
]