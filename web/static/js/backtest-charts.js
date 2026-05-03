/**
 * backtest-charts.js - Chart.js equity curve for backtest results.
 */
var BacktestCharts = (function() {
    'use strict';
    var equityChart = null;

    function drawEquity(stats) {
        var canvas = document.getElementById('bt-equity-chart');
        if (!canvas || typeof Chart === 'undefined') return;
        var ctx = canvas.getContext('2d');
        if (equityChart) equityChart.destroy();

        var initial = stats.initial || 5000;
        var final = stats.final || initial;
        var trades = stats.total_trades || 1;
        var points = [], current = initial;
        var step = (final - initial) / Math.max(trades, 1);

        for (var i = 0; i <= trades; i++) {
            points.push({x: i, y: current});
            current += step * 0.5;  /* linear - real trades PnL needed for true equity */
        }
        points.push({x: trades + 1, y: final});

        equityChart = new Chart(ctx, {
            type: 'line',
            data: {datasets: [{label: 'Equity', data: points,
                borderColor: '#26a69a', backgroundColor: 'rgba(38,166,154,0.1)',
                fill: true, pointRadius: 0, tension: 0.1}]},
            options: {
                responsive: true, maintainAspectRatio: false,
                plugins: {legend: {display: false}},
                scales: {
                    x: {type: 'linear', title: {display: true, text: 'Trade #'},
                        grid: {color: '#2a2a3e'}, ticks: {color: '#888'}},
                    y: {title: {display: true, text: 'USD'},
                        grid: {color: '#2a2a3e'}, ticks: {color: '#888'}}
                }
            }
        });
    }
    return {drawEquity: drawEquity};
})();
