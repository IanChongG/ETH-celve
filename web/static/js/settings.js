var SettingsTab = (function() {
    function init() {
        _load();
        var btn = document.getElementById('cfg-save-btn');
        if (btn) btn.addEventListener('click', _save);
    }
    function _load() {
        fetch('/api/config').then(function(r){return r.json()}).then(function(cfg){
            var ta = document.getElementById('cfg-editor');
            if (ta) ta.value = JSON.stringify(cfg, null, 2);
        });
    }
    function _save() {
        var ta = document.getElementById('cfg-editor');
        if (!ta) return;
        try {
            var cfg = JSON.parse(ta.value);
            fetch('/api/config', {method:'PUT', headers:{'Content-Type':'application/json'}, body:JSON.stringify(cfg)})
                .then(function(r){return r.json()}).then(function(){
                    var st = document.getElementById('cfg-status');
                    if (st) { st.textContent = '已保存 (需重启机器人)'; st.style.color = 'var(--accent-green)'; }
                });
        } catch(e) {
            var st = document.getElementById('cfg-status');
            if (st) { st.textContent = 'JSON错误: '+e.message; st.style.color = 'var(--accent-red)'; }
        }
    }
    return {init:init};
})();
