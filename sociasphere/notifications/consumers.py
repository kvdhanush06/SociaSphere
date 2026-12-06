from channels.generic.websocket import AsyncJsonWebsocketConsumer

MAX_FRAME_BYTES = 16 * 1024


class NotificationConsumer(AsyncJsonWebsocketConsumer):
    """Read-only socket per user.

    Every socket joins ``user:<id>`` as well as its own channel name, which is
    what lets a member removal disconnect all of somebody's tabs at once.
    """

    async def connect(self):
        user = self.scope.get('user')
        if not user or not user.is_authenticated:
            await self.close(code=4401)
            return

        self.group_name = 'user:%s' % user.pk
        self.user_channel = 'socket:%s' % user.pk
        self.conversation_count = 0

        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.channel_layer.group_add(self.user_channel, self.channel_name)
        await self.accept()

    async def disconnect(self, code):
        if hasattr(self, 'group_name'):
            await self.channel_layer.group_discard(self.group_name, self.channel_name)
            await self.channel_layer.group_discard(self.user_channel, self.channel_name)

    async def notification_new(self, event):
        await self.send_json({'kind': 'notification', **event['payload']})

    async def notification_disconnect(self, event):
        await self.close(code=4403)

    async def receive_json(self, content, **kwargs):
        # A JSON array or string has no .get, and every unrecognised event is
        # dropped rather than trusted.
        if not isinstance(content, dict):
            await self.send_json({'kind': 'error', 'detail': 'Malformed frame.'})
            return

        event = content.get('type')
        if event == 'ping':
            await self.send_json({'kind': 'pong'})
