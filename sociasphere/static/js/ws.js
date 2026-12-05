/* Websocket client. Reconnects with backoff and keeps a heartbeat running so
   intermediaries do not drop an idle socket. */
window.SociaWS = (function () {
  const BACKOFF_MIN_MS = 500;
  const BACKOFF_MAX_MS = 15000;
  const HEARTBEAT_MS = 30000;

  function urlFor(path) {
    return `${window.SOCIA_WS_SCHEME}://${location.host}${path}`;
  }

  function dial(path, handlers) {
    let socket = null;
    let backoff = BACKOFF_MIN_MS;
    let heartbeat = null;
    let closedByUs = false;

    function stopHeartbeat() {
      if (heartbeat !== null) {
        clearInterval(heartbeat);
        heartbeat = null;
      }
    }

    function open() {
      socket = new WebSocket(urlFor(path));

      socket.onopen = function () {
        backoff = BACKOFF_MIN_MS;
        stopHeartbeat();
        heartbeat = setInterval(function () {
          if (socket && socket.readyState === WebSocket.OPEN) {
            socket.send(JSON.stringify({ type: 'ping' }));
          }
        }, HEARTBEAT_MS);
      };

      socket.onmessage = function (event) {
        let payload;
        try {
          payload = JSON.parse(event.data);
        } catch (err) {
          return;
        }
        if (handlers && handlers.onEvent) {
          handlers.onEvent(payload);
        }
      };

      socket.onclose = function () {
        stopHeartbeat();
        if (closedByUs) {
          return;
        }
        setTimeout(open, backoff);
        backoff = Math.min(backoff * 2, BACKOFF_MAX_MS);
      };

      socket.onerror = function () {
        if (socket) {
          socket.close();
        }
      };
    }

    open();

    return {
      send: function (payload) {
        if (socket && socket.readyState === WebSocket.OPEN) {
          socket.send(JSON.stringify(payload));
        }
      },
      close: function () {
        closedByUs = true;
        stopHeartbeat();
        if (socket) {
          socket.close();
        }
      },
    };
  }

  return {
    connectNotifications: function (onEvent) {
      return dial('/ws/notifications/', { onEvent: onEvent });
    },
    connectChat: function (conversationId, onEvent) {
      return dial('/ws/conversation/' + conversationId + '/', { onEvent: onEvent });
    },
  };
})();