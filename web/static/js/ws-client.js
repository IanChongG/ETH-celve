/**
 * ws-client.js - WebSocket connection manager with auto-reconnect.
 */
var WSClient = (function() {
    'use strict';
    var ws = null, url = '', reconnectTimer = null;
    var reconnectDelay = 3000, maxReconnectDelay = 30000;
    var onMessageCallback = null;

    function connect(wsUrl, callback) {
        url = wsUrl;
        onMessageCallback = callback;
        _doConnect();
    }
    function _doConnect() {
        if (ws && ws.readyState === WebSocket.OPEN) return;
        try { ws = new WebSocket(url); } catch (e) { _scheduleReconnect(); return; }
        ws.onopen = function() {
            /*console.log('WS connected');*/
            reconnectDelay = 3000;
            document.dispatchEvent(new CustomEvent('ws-connected'));
        };
        ws.onmessage = function(e) {
            try {
                var msg = JSON.parse(e.data);
                if (onMessageCallback) onMessageCallback(msg);
                document.dispatchEvent(new CustomEvent('ws-message', {detail: msg}));
            } catch (ex) { /*console.warn('WS parse error:', ex);*/ }
        };
        ws.onclose = function(ev) {
            document.dispatchEvent(new CustomEvent('ws-disconnected', {detail: ev}));
            _scheduleReconnect();
        };
        ws.onerror = function(err) { /*console.error('WS error:', err);*/ };
    }
    function _scheduleReconnect() {
        if (reconnectTimer) return;
        reconnectTimer = setTimeout(function() {
            reconnectTimer = null;
            _doConnect();
            reconnectDelay = Math.min(reconnectDelay * 1.5, maxReconnectDelay);
        }, reconnectDelay);
    }
    function disconnect() {
        if (reconnectTimer) { clearTimeout(reconnectTimer); reconnectTimer = null; }
        if (ws) { ws.onclose = null; ws.close(); ws = null; }
    }
    function isConnected() { return ws && ws.readyState === WebSocket.OPEN; }
    return { connect: connect, disconnect: disconnect, isConnected: isConnected };
})();
