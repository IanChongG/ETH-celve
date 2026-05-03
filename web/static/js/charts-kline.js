/**
 * charts-kline.js - TradingView Lightweight Charts wrapper for ETH-USDT-SWAP.
 * Creates candlestick chart with DEMA tunnel and Supertrend overlays.
 */
var KLineChart = (function() {
    'use strict';
    var chart = null, candleSeries = null, demaShortSeries = null;
    var demaLongSeries = null, supertrendSeries = null, container = null;
    var _resizeObserver = null;

    function init(containerId) {
        container = document.getElementById(containerId);
        if (!container) { console.error('Chart container not found:', containerId); return false; }
        if (typeof LightweightCharts === 'undefined') {
            container.innerHTML = '<p style="color:#ffb74d;text-align:center;padding-top:180px;">'
                + 'Loading TradingView chart library...</p>';
            return false;
        }
        // Idempotent: if already initialized on same container, just resize and return
        if (chart && container) {
            _applySize();
            return true;
        }
        container.innerHTML = '';
        chart = LightweightCharts.createChart(container, {
            layout: { background: { color: '#1a1a2e' }, textColor: '#d1d4dc' },
            grid: { vertLines: { color: '#2a2a3e' }, horzLines: { color: '#2a2a3e' } },
            crosshair: { mode: 0 },
            timeScale: { timeVisible: true, secondsVisible: false, borderColor: '#485c7b' },
            rightPriceScale: { borderColor: '#485c7b' },
        });
        candleSeries = chart.addCandlestickSeries({
            upColor: '#26a69a', downColor: '#ef5350', borderDownColor: '#ef5350',
            borderUpColor: '#26a69a', wickDownColor: '#ef5350', wickUpColor: '#26a69a',
        });
        demaShortSeries = chart.addLineSeries({ color: '#42a5f5', lineWidth: 1, title: 'DEMA S' });
        demaLongSeries = chart.addLineSeries({ color: '#ab47bc', lineWidth: 1, title: 'DEMA L' });
        supertrendSeries = chart.addLineSeries({ color: '#ff7043', lineWidth: 2, title: 'Supertrend' });

        // Auto-resize chart when container changes size
        if (_resizeObserver) { _resizeObserver.disconnect(); }
        _resizeObserver = new ResizeObserver(function() {
            _applySize();
        });
        _resizeObserver.observe(container);

        return true;
    }

    function _applySize() {
        if (!chart || !container) return;
        var w = container.clientWidth;
        var h = container.clientHeight;
        if (w <= 0 || h <= 0) return;
        chart.applyOptions({ width: w, height: h });
    }

    function updateBar(barData) {
        if (!candleSeries) return;
        var time = _parseTime(barData.time);
        var candle = { time: time, open: barData.open, high: barData.high, low: barData.low, close: barData.close };
        try {
            candleSeries.update(candle);
        } catch (e) {
            // not an update, try setData
        }
        _updateIndicator(demaShortSeries, time, barData.tunnel_up);
        _updateIndicator(demaLongSeries, time, barData.tunnel_dn);
        _updateIndicator(supertrendSeries, time, barData.st_value);
    }

    function loadHistory(bars) {
        if (!candleSeries || !bars || !bars.length) return;
        var candles = [], demaS = [], demaL = [], st = [];
        for (var i = 0; i < bars.length; i++) {
            var b = bars[i];
            var time = _parseTime(b.time);
            candles.push({ time: time, open: b.open, high: b.high, low: b.low, close: b.close });
            if (b.tunnel_up > 0) demaS.push({ time: time, value: b.tunnel_up });
            if (b.tunnel_dn > 0) demaL.push({ time: time, value: b.tunnel_dn });
            if (b.st_value > 0 && b.st_value < 1e8) st.push({ time: time, value: b.st_value });
        }
        candleSeries.setData(candles);
        if (demaS.length) demaShortSeries.setData(demaS);
        if (demaL.length) demaLongSeries.setData(demaL);
        if (st.length) supertrendSeries.setData(st);
        chart.timeScale().fitContent();
    }

    function _parseTime(t) {
        if (!t) return Math.floor(Date.now() / 1000);
        if (typeof t === 'number') return t < 1e12 ? t : Math.floor(t / 1000);
        // Try "YYYY-MM-DD HH:MM:SS" format FIRST — parses as UTC to avoid
        // local-timezone offset (e.g. UTC+8 would shift by 8 hours).
        var parts = t.split(' ');
        if (parts.length >= 2) {
            var dateParts = parts[0].split('-');
            if (dateParts.length === 3) {
                var timeParts = parts[1].split(':');
                return Math.floor(Date.UTC(
                    parseInt(dateParts[0]), parseInt(dateParts[1]) - 1, parseInt(dateParts[2]),
                    parseInt(timeParts[0]), parseInt(timeParts[1]), parseInt(timeParts[2]) || 0
                ) / 1000);
            }
        }
        // Fallback: ISO format or other parseable string (already UTC)
        var d = new Date(t);
        if (!isNaN(d.getTime())) return Math.floor(d.getTime() / 1000);
        return Math.floor(Date.now() / 1000);
    }

    function _updateIndicator(series, time, value) {
        if (!series || value === undefined || value === null || value === 0) return;
        try { series.update({ time: time, value: value }); } catch (e) {}
    }

    function prependHistory(bars) {
        if (!candleSeries || !bars || !bars.length) return;

        // Save current visible range to prevent visual jump when setData resets scale
        var visibleRange = null;
        if (chart) {
            try { visibleRange = chart.timeScale().getVisibleRange(); } catch (e) {}
        }

        var candles = [], demaS = [], demaL = [], st = [];
        for (var i = 0; i < bars.length; i++) {
            var b = bars[i];
            var time = _parseTime(b.time);
            candles.push({ time: time, open: b.open, high: b.high, low: b.low, close: b.close });
            if (b.tunnel_up > 0) demaS.push({ time: time, value: b.tunnel_up });
            if (b.tunnel_dn > 0) demaL.push({ time: time, value: b.tunnel_dn });
            if (b.st_value > 0 && b.st_value < 1e8) st.push({ time: time, value: b.st_value });
        }
        _prependToSeries(candleSeries, candles);
        if (demaS.length) _prependToSeries(demaShortSeries, demaS);
        if (demaL.length) _prependToSeries(demaLongSeries, demaL);
        if (st.length) _prependToSeries(supertrendSeries, st);

        // Restore visible range to prevent chart from jumping to the newly prepended data
        if (visibleRange && chart) {
            try { chart.timeScale().setVisibleRange(visibleRange); } catch (e) {}
        }
    }

    function _prependToSeries(series, newData) {
        if (!series || !newData.length) return;
        try {
            var existing = series.dataByIndex ? [] : [];
            // get existing data via series.data() if available (LW Charts v4)
            if (typeof series.data === 'function') {
                existing = series.data();
            }
            var merged = newData.concat(existing);
            // Deduplicate by time
            var seen = {};
            var deduped = [];
            for (var i = merged.length - 1; i >= 0; i--) {
                var key = merged[i].time;
                if (!seen[key]) {
                    seen[key] = true;
                    deduped.unshift(merged[i]);
                }
            }
            series.setData(deduped);
        } catch (e) {
            // fallback: setData with new data only (may lose existing)
        }
    }

    function onVisibleRangeChange(callback) {
        if (!chart) return;
        chart.timeScale().subscribeVisibleTimeRangeChange(function(range) {
            if (range && callback) callback(range);
        });
    }

    function getEarliestBarTime() {
        if (!candleSeries) return null;
        try {
            if (typeof candleSeries.data === 'function') {
                var data = candleSeries.data();
                if (data && data.length > 0) return data[0].time;
            }
        } catch (e) {}
        return null;
    }

    return { init: init, updateBar: updateBar, loadHistory: loadHistory,
             prependHistory: prependHistory, onVisibleRangeChange: onVisibleRangeChange,
             getEarliestBarTime: getEarliestBarTime };
})();
