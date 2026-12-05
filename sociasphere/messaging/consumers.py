from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer


class ChatConsumer(AsyncJsonWebsocketConsumer):
    """Socket for one conversation.

    Membership is checked again on every inbound frame, not just at connect.
    A socket joined before somebody was removed would otherwise keep receiving
    the conversation for as long as it stayed open.
    """

    async def connect(self):
        user = self.scope.get('user')
        if not user or not user.is_authenticated:
            await self.close(code=4401)
            return

        self.user = user
        self.conversation_id = int(self.scope['url_route']['kwargs']['conversation_id'])
        self.group_name = 'conversation_%s' % self.conversation_id

        if not await self._is_member():
            await self.close(code=4403)
            return

        profile = getattr(user, 'profile', None)
        if profile is not None and profile.is_suspended:
            await self.close(code=4403)
            return

        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()
        await self._touch_presence(True)
        await self._send_group('presence', {'user': user.username, 'online': True})

    async def disconnect(self, code):
        if not hasattr(self, 'group_name'):
            return
        await self._send_group('presence', {'user': self.user.username, 'online': False})
        await self.channel_layer.group_discard(self.group_name, self.channel_name)
        await self._touch_presence(False)

    async def receive_json(self, content, **kwargs):
        if not isinstance(content, dict):
            await self.send_json({'kind': 'error', 'detail': 'Malformed frame.'})
            return

        event = content.get('type')

        if event == 'ping':
            await self.send_json({'kind': 'pong'})
            return

        if event not in ('typing', 'read'):
            # Anything else is ignored rather than guessed at.
            return

        if not await self._is_member():
            await self.close(code=4403)
            return

        if event == 'typing':
            if await self._allow_typing():
                await self._send_group('typing', {'user': self.user.username})
            return

        await self._mark_read()
        await self._send_group('read', {'user': self.user.username})

    async def chat_event(self, event):
        if not await self._is_member():
            await self.close(code=4403)
            return
        await self.send_json(event['payload'])

    @database_sync_to_async
    def _is_member(self):
        from .models import Conversation
        from .services import is_member

        conversation = Conversation.objects.filter(id=self.conversation_id).first()
        if conversation is None or not is_member(self.user, conversation):
            return False
        if conversation.kind == Conversation.Kind.DIRECT:
            return conversation.request_status == Conversation.RequestStatus.ACCEPTED
        return True

    @database_sync_to_async
    def _mark_read(self):
        from .models import Conversation
        from .services import mark_read

        mark_read(self.user, Conversation(id=self.conversation_id))

    @database_sync_to_async
    def _allow_typing(self):
        from .services import touch_typing

        return touch_typing(self.user, self.conversation_id)

    @database_sync_to_async
    def _touch_presence(self, online):
        from .services import add_presence, drop_presence

        if online:
            add_presence(self.user.pk)
        else:
            drop_presence(self.user.pk)

    async def _send_group(self, kind, data):
        await self.channel_layer.group_send(
            self.group_name,
            {'type': 'chat.event', 'payload': {'kind': kind, **data}},
        )
