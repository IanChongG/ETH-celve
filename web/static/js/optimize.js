var OptimizeTab = (function() {
    var pollTimer = null;
    function init() {
        var btn = document.getElementById('opt-run-btn');
        if (btn) btn.addEventListener('click', function() {
            var stages = [];
            if (document.getElementById('opt-st1') && document.getElementById('opt-st1').checked) stages.push(1);
            if (document.getElementById('opt-st2') && document.getElementById('opt-st2').checked) stages.push(2);
            fetch('/api/optimize/run', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({stages:stages.length?stages:[1,2]})})
                .then(function(r){return r.json()}).then(function(d){_poll(d.run_id);});
        });
    }
    function _poll(runId) {
        pollTimer = setInterval(function(){
            fetch('/api/optimize/status/'+runId).then(function(r){return r.json()}).then(function(s){
                var p = document.getElementById('opt-progress');
                if (p) { p.style.width = (s.progress||0)+'%'; p.textContent = (s.progress||0)+'%'; }
                var st = document.getElementById('opt-stage');
                if (st) st.textContent = s.stage || '';
                if (s.status === 'done') { clearInterval(pollTimer); _show(s); }
            });
        }, 3000);
    }
    function _show(s) {
        var el = document.getElementById('opt-results');
        if (!el || !s.results) return;
        var rows = s.results.map(function(r,i){return '<tr><td>'+(i+1)+'</td><td>'+JSON.stringify(r.params)+'</td><td><b>'+r.score.toFixed(2)+'</b></td></tr>';}).join('');
        el.innerHTML = '<h4>优化完成 (最佳评分: '+s.best_score.toFixed(2)+')</h4><table><tr><th>#</th><th>参数</th><th>评分</th></tr>'+rows+'</table>';
    }
    return {init:init};
})();
