from django.shortcuts import get_object_or_404
from django.db.models import Q
from django.db.models import Count, F

from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status

from django.db import transaction
from django.contrib.auth import get_user_model

from .models import Ticket, TicketEvent

from .serializers import (
    TicketImportSerializer,
    TicketListQuerySerializer,
    TicketSerializer,
    TicketEventSerializer,
    TicketUpdateSerializer
)

from .services import import_tickets

class TicketImportView(APIView):

    permission_classes = [IsAuthenticated]

    def post(self, request):

        # 1. Validate incoming data.
        serializer = TicketImportSerializer(
            data=request.data
        )

        serializer.is_valid(raise_exception=True)

        # 2. Extract validated tickets.
        tickets = serializer.validated_data["tickets"]

        # 3. Execute import service.
        result = import_tickets(tickets)

        # 4. Return import statistics.
        return Response(
            result,
            status=status.HTTP_200_OK
        )

class TicketListView(APIView):

    permission_classes = [IsAuthenticated]

    def get(self, request):

        # 1. Validate query parameters.
        serializer = TicketListQuerySerializer(
            data=request.query_params
        )

        serializer.is_valid(raise_exception=True)

        filters = serializer.validated_data

        # 2. Get all tickets.
        queryset = Ticket.objects.all()

        # 3. Apply individual filters.
        if "status" in filters:
            queryset = queryset.filter(
                status=filters["status"]
            )

        if "category" in filters:
            queryset = queryset.filter(
                category=filters["category"]
            )

        if "priority" in filters:
            queryset = queryset.filter(
                priority=filters["priority"]
            )

        # 4. Search subject and body.
        search_query = filters.get("q", "")

        if search_query:
            queryset = queryset.filter(
                Q(subject__icontains=search_query) |
                Q(body__icontains=search_query)
            )

        # 5. Calculate pagination.
        page = filters["page"]
        limit = filters["limit"]

        total = queryset.count()

        total_pages = (
            total + limit - 1
        ) // limit

        start = (page - 1) * limit
        end = start + limit

        # 6. Retrieve only the requested records.
        tickets = queryset.order_by(
            "-created_at"
        )[start:end]

        # 7. Serialize results.
        ticket_serializer = TicketSerializer(
            tickets,
            many=True
        )

        # 8. Return paginated response.
        return Response(
            {
                "data": ticket_serializer.data,
                "page": page,
                "pageSize": limit,
                "total": total,
                "totalPages": total_pages
            },
            status=status.HTTP_200_OK
        )

class TicketDetailView(APIView):

    permission_classes = [IsAuthenticated]

    def get(self, request, ticket_id):

        # 1. Retrieve ticket and its related events.
        ticket = get_object_or_404(
            Ticket.objects.prefetch_related("events"),
            id=ticket_id
        )

        # 2. Serialize ticket information.
        ticket_data = TicketSerializer(ticket).data

        # 3. Retrieve and serialize audit events.
        events = ticket.events.all()

        events_data = TicketEventSerializer(
            events,
            many=True
        ).data

        # 4. Return combined response.
        return Response(
            {
                "ticket": ticket_data,
                "events": events_data
            },
            status=status.HTTP_200_OK
        )

    @transaction.atomic
    def patch(self, request, ticket_id):

        # 1. Retrieve and lock the ticket.
        ticket = get_object_or_404(
            Ticket.objects.select_for_update(),
            id=ticket_id
        )

        # 2. Validate incoming data.
        serializer = TicketUpdateSerializer(
            data=request.data
        )

        serializer.is_valid(raise_exception=True)

        updates = serializer.validated_data

        # 3. Validate assignee if provided.
        if "assigneeId" in updates:

            assignee_id = updates["assigneeId"]

            if assignee_id is not None:

                User = get_user_model()

                if not User.objects.filter(
                    id=assignee_id
                ).exists():

                    return Response(
                        {
                            "error": {
                                "code": "NOT_FOUND",
                                "message": "Assignee not found."
                            }
                        },
                        status=status.HTTP_404_NOT_FOUND
                    )

        # 4. Track changes.
        changed_fields = []
        events = []

        actor = (
            request.headers.get("X-Agent", "").strip()
            or request.user.email
        )

        category_changed = False
        status_changed_from_open = False

        # API field -> Model field -> Event field
        field_mapping = {
            "category": (
                "category",
                TicketEvent.Field.CATEGORY
            ),
            "priority": (
                "priority",
                TicketEvent.Field.PRIORITY
            ),
            "status": (
                "status",
                TicketEvent.Field.STATUS
            ),
            "assigneeId": (
                "assignee_id",
                TicketEvent.Field.ASSIGNEE_ID
            )
        }

        # 5. Compare old and new values.
        for api_field, new_value in updates.items():

            model_field, event_field = field_mapping[api_field]

            old_value = getattr(ticket, model_field)

            if old_value != new_value:

                setattr(ticket, model_field, new_value)

                changed_fields.append(model_field)

                # Track category changes.
                if api_field == "category":
                    category_changed = True

                # Track transitions from OPEN.
                if (
                    api_field == "status"
                    and old_value == Ticket.Status.OPEN
                    and new_value != Ticket.Status.OPEN
                ):
                    status_changed_from_open = True

                # 6. Prepare audit event.
                events.append(
                    TicketEvent(
                        ticket=ticket,
                        field=event_field,
                        old_value=(
                            str(old_value)
                            if old_value is not None
                            else None
                        ),
                        new_value=(
                            str(new_value)
                            if new_value is not None
                            else None
                        ),
                        actor=actor
                    )
                )

        # 7. Apply review and override flags.
        extra_fields = []

        if category_changed:
            ticket.is_human_override = True
            extra_fields.append("is_human_override")

        if category_changed or status_changed_from_open:
            ticket.is_reviewed = True
            extra_fields.append("is_reviewed")

        # 8. Save actual changes.
        if changed_fields:

            ticket.save(
                update_fields=list(
                    set(changed_fields + extra_fields + ["updated_at"])
                )
            )

            # 9. Save all audit events.
            TicketEvent.objects.bulk_create(events)

        # 10. Return updated ticket and history.
        ticket_data = TicketSerializer(ticket).data

        event_data = TicketEventSerializer(
            ticket.events.all(),
            many=True
        ).data

        return Response(
            {
                "ticket": ticket_data,
                "events": event_data
            },
            status=status.HTTP_200_OK
        )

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