/**
 * dashboard.js - Dashboard tab logic: position panel, account overview, log stream.
 * Listens to WebSocket events and updates DOM accordingly.
 */
var Dashboard = (function() {
    'use strict';
    var logMaxLines = 200;
    var chartInitialized = false;

    function init() {
        document.addEventListener('ws-message', _onWSEvent);
        document.addEventListener('ws-connected', _onWSConnected);
        document.addEventListener('ws-disconnected', _onWSDisconnected);
        _loadChartHistory();
    }

    function _onWSConnected() {
        var el = document.getElementById('ws-indicator');
        if (el) { el.className = 'status-dot status-running'; }
        var st = document.getElementById('connection-status');
        if (st) st.textContent = 'WebSocket: 已连接';
    }

    function _onWSDisconnected() {
        var el = document.getElementById('ws-indicator');
        if (el) { el.className = 'status-dot status-stopped'; }
        var st = document.getElementById('connection-status');
        if (st) st.textContent = 'WebSocket: 断开 (自动重连中)';
    }

    function _onWSEvent(e) {
        var msg = e.detail;
        if (!msg || !msg.type) return;
        var d = msg.data || {};

        switch (msg.type) {
            case 'bar':
                _onBar(d);
                break;
            case 'position_open':
                _onPositionOpen(d);
                break;
            case 'position_close':
                _onPositionClose(d);
                break;
            case 'log':
                _onLog(d);
                break;
            case 'signal':
                _onSignal(d);
                break;
            case 'status':
                _onStatus(d);
                break;
        }
    }

    function _loadChartHistory() {
        fetch('/api/candles?limit=200')
            .then(function(r) { return r.json(); })
            .then(function(data) {
                if (data.bars && data.bars.length > 0 && typeof KLineChart !== 'undefined') {
                    KLineChart.init('chart-container');
                    KLineChart.loadHistory(data.bars);
                    chartInitialized = true;
                }
            })
            .catch(function(err) { console.error('Failed to load candles:', err); });
    }

    function _onBar(barData) {
        if (!chartInitialized && typeof LightweightCharts !== 'undefined') {
            KLineChart.init('chart-container');
            chartInitialized = true;
        }
        if (typeof KLineChart !== 'undefined') {
            KLineChart.updateBar(barData);
        }
        document.getElementById('last-update');
        var lu = document.getElementById('last-update');
        if (lu) lu.textContent = '最后K线: ' + (barData.time || '');
    }

    function _onPositionOpen(d) {
        var el = document.getElementById('position-info');
        if (el) {
            el.innerHTML = '方向: <b style="color:' + (d.side === 'LONG' ? '#26a69a' : '#ef5350') + '">'
                + d.side + '</b>\n入场价: ' + (d.entry_price || '?')
                + '\n数量: ' + (d.size || '?') + ' ETH\n止损价: ' + (d.sl || '?');
        }
    }

    function _onPositionClose(d) {
        var el = document.getElementById('position-info');
        if (el) el.textContent = '无持仓 (上次出场: ' + (d.reason || '?') + ')';
    }

    function _onLog(d) {
        var el = document.getElementById('log-stream');
        if (!el) return;
        var cls = 'log-' + (d.level || 'info').toLowerCase();
        var line = '<span class="' + cls + '">' + (d.time || '') + ' ' + _escapeHtml(d.msg || '') + '</span>';
        el.innerHTML += line + '\n';
        el.scrollTop = el.scrollHeight;
        var lines = el.innerHTML.split('\n');
        if (lines.length > logMaxLines) el.innerHTML = lines.slice(-logMaxLines).join('\n');
    }

    function _onSignal(d) {
        var el = document.getElementById('log-stream');
        if (!el) return;
        var cls = 'log-warn';
        var line = '<span class="' + cls + '">>>> 信号: ' + d.side + ' @ ' + (d.price || '?') + ' SL=' + (d.sl || '?') + '</span>';
        el.innerHTML += line + '\n';
        el.scrollTop = el.scrollHeight;
    }

    function _onStatus(d) {
        var el = document.getElementById('bot-status');
        if (el) {
            var mode = d.dry_run ? ' (模拟盘)' : ' (实盘)';
            el.textContent = '机器人: ' + (d.running ? '运行中' + mode : '停止');
        }
    }

    function _escapeHtml(str) {
        var div = document.createElement('div');
        div.appendChild(document.createTextNode(str));
        return div.innerHTML;
    }

    return { init: init };
})();
