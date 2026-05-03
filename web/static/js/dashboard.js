/**
 * dashboard.js - Dashboard tab logic: position panel, account overview, log stream.
 * Listens to WebSocket events and updates DOM accordingly.
 * Supports infinite-scroll: auto-loads older K-line data when user scrolls left.
 */
var Dashboard = (function() {
    'use strict';
    var logMaxLines = 200;
    var chartReady = false;
    var defaultLimit = 1000;
    var isLoadingMore = false;
    var allDataLoaded = false;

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
        var url = '/api/candles?limit=' + defaultLimit;
        fetch(url)
            .then(function(r) { return r.json(); })
            .then(function(data) {
                if (typeof KLineChart === 'undefined') return;
                KLineChart.init('chart-container');
                chartReady = true;
                if (data.bars && data.bars.length > 0) {
                    KLineChart.loadHistory(data.bars);
                }
                _updateBarCount();
                _setupAutoLoad();
            })
            .catch(function(err) { console.error('Failed to load candles:', err); });
    }

    function _setupAutoLoad() {
        if (typeof KLineChart === 'undefined' || !KLineChart.onVisibleRangeChange) return;
        KLineChart.onVisibleRangeChange(function(range) {
            if (isLoadingMore || allDataLoaded) return;
            var earliest = KLineChart.getEarliestBarTime();
            if (earliest === null) return;
            // If visible range includes or is near the earliest loaded bar, fetch older data
            if (range.from <= earliest) {
                _loadOlderBars(earliest);
            }
        });
    }

    function _loadOlderBars(beforeTime) {
        if (isLoadingMore || allDataLoaded) return;
        isLoadingMore = true;
        var beforeISO = new Date(beforeTime * 1000).toISOString().slice(0, 19);
        var url = '/api/candles?limit=' + defaultLimit + '&before=' + encodeURIComponent(beforeISO);
        fetch(url)
            .then(function(r) { return r.json(); })
            .then(function(data) {
                if (!data.bars || data.bars.length === 0) {
                    allDataLoaded = true;
                    isLoadingMore = false;
                    return;
                }
                if (data.bars.length <= 1) {
                    allDataLoaded = true;
                }
                if (typeof KLineChart !== 'undefined') {
                    KLineChart.prependHistory(data.bars);
                }
                _updateBarCount();
                // Set isLoadingMore AFTER prependHistory to prevent
                // setVisibleRange from triggering another immediate fetch
                isLoadingMore = false;
            })
            .catch(function(err) {
                isLoadingMore = false;
                console.error('Failed to load older candles:', err);
            });
    }

    function _updateBarCount() {
        var info = document.getElementById('chart-bar-count');
        if (!info || typeof KLineChart === 'undefined') return;
        var t = KLineChart.getEarliestBarTime();
        if (t) {
            var d = new Date(t * 1000);
            var ds = d.toISOString().slice(0, 10);
            info.textContent = '(← ' + ds + '  ·  滚轮缩放 | 拖拽平移)';
        }
    }

    function _onBar(barData) {
        if (!chartReady && typeof KLineChart !== 'undefined') {
            KLineChart.init('chart-container');
            chartReady = true;
        }
        if (typeof KLineChart !== 'undefined') {
            KLineChart.updateBar(barData);
        }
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
