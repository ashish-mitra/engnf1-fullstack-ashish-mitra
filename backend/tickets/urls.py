from django.urls import path
from .views import (
    TicketImportView,
    TicketListView,
    TicketDetailView
)


urlpatterns = [
    path(
        "tickets/import",
        TicketImportView.as_view(),
        name="ticket-import"
    ),

    path(
        "tickets",
        TicketListView.as_view(),
        name="ticket-list"
    ),

    path(
        "tickets/<int:ticket_id>",
        TicketDetailView.as_view(),
        name="ticket-detail"
    ),
]