"""
Message REST API views.
"""

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.client_ip import get_client_ip
from apps.infra.accounts_app.auth import resolve_api_key

from ..models import Channel, ChannelMembership, Message, Participant
from ..serializers import AgentSendMessageSerializer, MessageSerializer


class MessageListView(generics.ListAPIView):
    """
    GET /comms/api/channels/<slug>/messages/  -- Paginated message history

    Query params:
        before  -- ISO timestamp cursor for pagination
        limit   -- page size (default 50, max 100)
        search  -- filter by text content
    """

    serializer_class = MessageSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        slug = self.kwargs["channel_slug"]

        # Tenant scoping: only a MEMBER may read a channel's message history.
        # Without this check any authenticated user could dump the full history
        # of ANY channel by slug (including private/DM channels) -- a
        # cross-tenant read IDOR. Mirrors the membership check the write-path
        # (AgentSendMessageView.post) enforces before creating a message.
        user = self.request.user
        try:
            participant = Participant.objects.get(user=user, participant_type="user")
        except Participant.DoesNotExist:
            return Message.objects.none()

        if not ChannelMembership.objects.filter(
            channel__slug=slug, participant=participant
        ).exists():
            return Message.objects.none()

        qs = (
            Message.objects.filter(channel__slug=slug, is_deleted=False)
            .select_related("sender")
            .order_by("-created_at")
        )

        # Cursor pagination: messages before a timestamp
        before = self.request.query_params.get("before")
        if before:
            qs = qs.filter(created_at__lt=before)

        # Text search
        search = self.request.query_params.get("search")
        if search:
            qs = qs.filter(text__icontains=search)

        # Limit
        limit = self.request.query_params.get("limit", 50)
        try:
            limit = min(int(limit), 100)
        except (ValueError, TypeError):
            limit = 50

        return qs[:limit]


class AgentSendMessageView(APIView):
    """
    POST /comms/api/agent/send/  -- Send message as agent (token auth)

    Header: Authorization: Bearer <api_key>
    """

    permission_classes = []  # Custom auth below

    def post(self, request):
        # Authenticate via Bearer token
        participant = self._authenticate_agent(request)
        if participant is None:
            return Response(
                {"detail": "Invalid or missing API token"},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        serializer = AgentSendMessageSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        data = serializer.validated_data
        channel_slug = data["channel_slug"]

        # Verify channel and membership
        try:
            channel = Channel.objects.get(slug=channel_slug, is_archived=False)
        except Channel.DoesNotExist:
            return Response(
                {"detail": "Channel not found"}, status=status.HTTP_404_NOT_FOUND
            )

        if not ChannelMembership.objects.filter(
            channel=channel, participant=participant
        ).exists():
            return Response(
                {"detail": "Not a member of this channel"},
                status=status.HTTP_403_FORBIDDEN,
            )

        # Create message
        parent = None
        if data["parent_id"]:
            try:
                parent = Message.objects.get(id=data["parent_id"], channel=channel)
            except Message.DoesNotExist:
                return Response(
                    {"detail": "Parent message not found"},
                    status=status.HTTP_404_NOT_FOUND,
                )

        message = Message.objects.create(
            channel=channel,
            sender=participant,
            text=data["text"],
            parent=parent,
            attachments=data["attachments"],
            metadata=data["metadata"],
        )

        # Broadcast to WebSocket group
        channel_layer = get_channel_layer()
        if channel_layer:
            group_name = f"comms_channel_{channel_slug}"
            sender_data = {
                "id": participant.id,
                "display_name": participant.display_name,
                "participant_type": participant.participant_type,
            }
            async_to_sync(channel_layer.group_send)(
                group_name,
                {
                    "type": "message.new",
                    "message": {
                        "id": message.id,
                        "channel_id": message.channel_id,
                        "sender": sender_data,
                        "text": message.text,
                        "attachments": message.attachments,
                        "parent_id": message.parent_id,
                        "is_edited": False,
                        "edited_at": None,
                        "metadata": message.metadata,
                        "created_at": message.created_at.isoformat(),
                    },
                },
            )

        return Response(MessageSerializer(message).data, status=status.HTTP_201_CREATED)

    @staticmethod
    def _authenticate_agent(request):
        """Resolve Participant from Authorization: Bearer <token> header."""
        auth_header = request.META.get("HTTP_AUTHORIZATION", "")
        if not auth_header.startswith("Bearer "):
            return None

        # The Hub's one validator: revoked, expired and deactivated-owner
        # keys are refused here exactly as on every other API surface.
        api_key, _reason = resolve_api_key(auth_header[7:], get_client_ip(request))
        if api_key is None:
            return None

        try:
            return Participant.objects.get(api_key=api_key, participant_type="agent")
        except Participant.DoesNotExist:
            return None
