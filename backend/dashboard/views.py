from django.shortcuts import render

# Create your views here.
from django.db.models import Count, F

from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status

from tickets.models import Ticket

class TicketStatsView(APIView):

    permission_classes = [IsAuthenticated]

    def get(self, request):

        # 1. Initialize all available choices with zero.
        by_category = {
            value: 0
            for value, label in Ticket.Category.choices
        }

        by_priority = {
            value: 0
            for value, label in Ticket.Priority.choices
        }

        by_status = {
            value: 0
            for value, label in Ticket.Status.choices
        }

        # 2. Aggregate category counts.
        category_counts = (
            Ticket.objects
            .values("category")
            .annotate(count=Count("id"))
        )

        for item in category_counts:
            by_category[item["category"]] = item["count"]

        # 3. Aggregate priority counts.
        priority_counts = (
            Ticket.objects
            .values("priority")
            .annotate(count=Count("id"))
        )

        for item in priority_counts:
            by_priority[item["priority"]] = item["count"]

        # 4. Aggregate status counts.
        status_counts = (
            Ticket.objects
            .values("status")
            .annotate(count=Count("id"))
        )

        for item in status_counts:
            by_status[item["status"]] = item["count"]

        # 5. Calculate reviewed tickets.
        reviewed_tickets = Ticket.objects.filter(
            is_reviewed=True
        )

        reviewed_count = reviewed_tickets.count()

        # 6. Calculate model agreement.
        agreement_count = reviewed_tickets.filter(
            category=F("auto_category")
        ).count()

        # 7. Avoid division by zero.
        model_agreement_rate = (
            round((agreement_count / reviewed_count) * 100, 2)
            if reviewed_count > 0
            else 0.0
        )

        # 8. Return statistics.
        return Response(
            {
                "byCategory": by_category,
                "byPriority": by_priority,
                "byStatus": by_status,
                "reviewedCount": reviewed_count,
                "modelAgreementRate": model_agreement_rate
            },
            status=status.HTTP_200_OK
        )