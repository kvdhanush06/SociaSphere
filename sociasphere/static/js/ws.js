/* Websocket client. Reconnects with backoff and keeps a heartbeat running so
   intermediaries do not drop an idle socket. */
window.SociaWS = (function () {
  const BACKOFF_MIN_MS = 500;
  const BACKOFF_MAX_MS = 15000;
  const HEARTBEAT_MS = 30000;

  function urlFor(websocketPath) {
    return `${window.SOCIA_WS_SCHEME}://${location.host}${websocketPath}`;
  }

  function dial(websocketPath, eventHandlers) {
    let webSocket = null;
    let reconnectDelayMs = BACKOFF_MIN_MS;
    let heartbeatIntervalId = null;
    let closedByClient = false;

    function stopHeartbeat() {
      if (heartbeatIntervalId !== null) {
        clearInterval(heartbeatIntervalId);
        heartbeatIntervalId = null;
      }
    }

    function openSocket() {
      webSocket = new WebSocket(urlFor(websocketPath));

      webSocket.onopen = function () {
        reconnectDelayMs = BACKOFF_MIN_MS;
        stopHeartbeat();
        heartbeatIntervalId = setInterval(function () {
          if (webSocket && webSocket.readyState === WebSocket.OPEN) {
            webSocket.send(JSON.stringify({ type: 'ping' }));
          }
        }, HEARTBEAT_MS);
      };

      webSocket.onmessage = function (messageEvent) {
        let messageData;
        try {
          messageData = JSON.parse(messageEvent.data);
        } catch (error) {
          return;
        }
        if (eventHandlers && eventHandlers.onEvent) {
          eventHandlers.onEvent(messageData);
        }
      };

      webSocket.onclose = function () {
        stopHeartbeat();
        if (closedByClient) {
          return;
        }
        setTimeout(openSocket, reconnectDelayMs);
        reconnectDelayMs = Math.min(reconnectDelayMs * 2, BACKOFF_MAX_MS);
      };

      webSocket.onerror = function () {
        if (webSocket) {
          webSocket.close();
        }
      };
    }

    openSocket();

    return {
      send: function (messageData) {
        if (webSocket && webSocket.readyState === WebSocket.OPEN) {
          webSocket.send(JSON.stringify(messageData));
        }
      },
      close: function () {
        closedByClient = true;
        stopHeartbeat();
        if (webSocket) {
          webSocket.close();
        }
      },
    };
  }

  return {
    connectNotifications: function (handleNotification) {
      return dial('/ws/notifications/', { onEvent: handleNotification });
    },
    connectChat: function (conversationId, handleChatEvent) {
      const websocketPath = '/ws/conversation/' + conversationId + '/';
      return dial(websocketPath, { onEvent: handleChatEvent });
    },
  };
})();
