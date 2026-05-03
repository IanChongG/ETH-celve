/**
 * app.js - Application initialization and tab routing.
 */
(function() {
    'use strict';

    function init() {
        _setupTabs();
        _setupBotControls();
        _initWS();

        // Init dashboard after DOM ready
        if (typeof Dashboard !== 'undefined') {
            Dashboard.init();
        }
    }

    function _setupTabs() {
        var btns = document.querySelectorAll('[data-tab]');
        btns.forEach(function(btn) {
            btn.addEventListener('click', function() {
                document.querySelectorAll('tab-content').forEach(function(tc) {
                    tc.classList.remove('active');
                });
                var target = document.getElementById('tab-' + btn.dataset.tab);
                if (target) target.classList.add('active');
            });
        });
    }

    function _setupBotControls() {
        var btn = document.getElementById('btn-toggle-bot');
        if (!btn) return;
        var running = false;

        btn.addEventListener('click', function() {
            if (running) {
                fetch('/api/bot/stop', {method: 'POST'})
                    .then(function(r) { return r.json(); })
                    .then(function(d) {
                        running = false;
                        btn.textContent = '启动模拟盘';
                        _addLog('info', d.message);
                    });
            } else {
                fetch('/api/bot/start', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({dry_run: true})
                }).then(function(r) {
                    if (r.ok) return r.json();
                    return r.json().then(function(err) { throw new Error(err.detail); });
                }).then(function(d) {
                    running = true;
                    btn.textContent = '停止机器人';
                    _addLog('info', d.message);
                }).catch(function(err) {
                    _addLog('error', '启动失败: ' + err.message);
                });
            }
        });
    }

    function _initWS() {
        if (typeof WSClient === 'undefined') { console.error('WSClient not loaded'); return; }
        var wsUrl = 'ws://' + location.host + '/ws';
        WSClient.connect(wsUrl, function(msg) {
            // handled by Dashboard via CustomEvent
        });
    }

    function _addLog(level, msg) {
        var el = document.getElementById('log-stream');
        if (!el) return;
        var now = new Date().toLocaleTimeString();
        el.innerHTML += '<span class="log-' + level + '">' + now + ' ' + msg + '</span>\n';
        el.scrollTop = el.scrollHeight;
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }
})();
