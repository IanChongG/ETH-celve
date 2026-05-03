/**
 * backtest.js - Backtest tab: parameter form, run button, results display.
 */
var BacktestTab = (function() {
    'use strict';
    var pollTimer = null;

    function init() {
        var btn = document.getElementById('bt-run-btn');
        if (btn) btn.addEventListener('click', _onRun);
        _loadHistory();
    }

    function _onRun() {
        var cfg = {
            indicators: {
                supertrend: {atr_period: _val('bt-atr-p',8), atr_multiplier: _val('bt-atr-m',4.0)},
                dema_short: {length: _val('bt-dema-s',144)},
                dema_long: {length: _val('bt-dema-l',169)}
            },
            risk: {min_stop_distance_pct: _val('bt-sl-dist',0.0032),
                   vol_multiplier: _val('bt-vol-m',0.75), candle_strength: _val('bt-str',0.60)}
        };
        fetch('/api/backtest/run', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({config: cfg, capital_pct: _val('bt-capital-pct',5),
                leverage: _val('bt-leverage',100), initial_capital: _val('bt-capital',5000),
                slippage_pct: _val('bt-slippage',0.0003)})
        }).then(function(r){return r.json()}).then(function(d){
            _pollStatus(d.run_id);
        });
    }

    function _pollStatus(runId) {
        pollTimer = setInterval(function(){
            fetch('/api/backtest/status/' + runId).then(function(r){return r.json()}).then(function(s){
                var p = document.getElementById('bt-progress');
                if (p) { p.style.width = (s.progress||0) + '%'; p.textContent = (s.progress||0) + '%'; }
                if (s.status === 'done') { clearInterval(pollTimer); _showResults(s.stats); }
                if (s.status === 'error') { clearInterval(pollTimer); }
            });
        }, 2000);
    }

    function _showResults(stats) {
        if (!stats) return;
        var s = stats;
        var el = document.getElementById('bt-results');
        if (!el) return;
        el.innerHTML = '<div class="card" style="padding:1rem;margin-top:1rem;"><table>' +
            '<tr><td>收益率</td><td><b>' + (s.total_return||0).toFixed(1) + '%</b></td>' +
            '<td>夏普</td><td><b>' + (s.sharpe||0).toFixed(2) + '</b></td></tr>' +
            '<tr><td>胜率</td><td><b>' + (s.win_rate||0).toFixed(1) + '%</b></td>' +
            '<td>最大回撤</td><td><b>' + (s.max_drawdown||0).toFixed(1) + '%</b></td></tr>' +
            '<tr><td>盈亏比</td><td><b>' + (s.profit_factor||0).toFixed(2) + '</b></td>' +
            '<td>交易数</td><td><b>' + (s.total_trades||0) + '</b></td></tr>' +
            '<tr><td>初始资金</td><td>$<b>' + ((s.initial||0).toFixed(0)) + '</b></td>' +
            '<td>最终资金</td><td>$<b>' + ((s.final||0).toFixed(0)) + '</b></td></tr>' +
            '<tr><td>做多</td><td><b>' + (s.longs||0) + '</b></td>' +
            '<td>做空</td><td><b>' + (s.shorts||0) + '</b></td></tr>' +
            '<tr><td>爆仓</td><td><b style="color:var(--accent-red)">' + (s.liquidations||0) + '</b></td>' +
            '<td>月均收益</td><td><b>' + (s.avg_win||0).toFixed(1) + '</b></td></tr>' +
            '</table></div>';
        if (typeof BacktestCharts !== 'undefined') BacktestCharts.drawEquity(s);
    }

    function _val(id, def) { var el = document.getElementById(id); return el ? parseFloat(el.value) || def : def; }
    function _loadHistory() { /* stub */ }
    return {init: init};
})();
