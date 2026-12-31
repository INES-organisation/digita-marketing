/* Éditeur de devis POLYS (20/12/2026) : lignes ajoutées/supprimées, totaux en direct, aperçu PDF d'INES
   régénéré 700 ms après la dernière frappe (rien n'est enregistré tant qu'on ne clique pas « Enregistrer »). */
(function () {
    var root = document.querySelector('.ps-editor');
    if (!root) return;
    var form = document.getElementById('devis-form');
    var body = document.getElementById('dv-lines');
    var tpl = document.getElementById('dv-line-tpl');
    var frame = document.getElementById('dv-preview');
    var state = document.getElementById('dv-preview-state');
    var fmt = new Intl.NumberFormat('fr-FR', { style: 'currency', currency: 'EUR' });
    var timer = null, lastUrl = null, seq = 0;

    function num(v) {
        var n = parseFloat(String(v || '').replace(/\s|\u202f|€|%/g, '').replace(',', '.'));
        return isNaN(n) ? null : n;
    }

    function totals() {
        var defTax = num(form.tax_rate.value);
        if (defTax === null) defTax = 0;
        var ht = 0, tva = 0;
        body.querySelectorAll('tr').forEach(function (tr) {
            var q = num(tr.querySelector('[name="lines[qty][]"]').value);
            var p = num(tr.querySelector('[name="lines[price][]"]').value);
            var t = num(tr.querySelector('[name="lines[tva][]"]').value);
            var line = (q || 0) * (p || 0);
            tr.querySelector('.ps-line-total').textContent = p === null ? '—' : fmt.format(line);
            ht += line;
            tva += line * ((t === null ? defTax : t) / 100);
        });
        var mode = form.discount_mode.value, d = num(form.discount_value.value) || 0, ratio = 1;
        if (mode === 'percent' && d > 0 && d < 100) ratio = 1 - d / 100;
        if (mode === 'amount' && d > 0 && ht > 0) ratio = Math.max(0, ht - d) / ht;
        document.getElementById('dv-ht').textContent = fmt.format(ht * ratio);
        document.getElementById('dv-tva').textContent = fmt.format(tva * ratio);
        document.getElementById('dv-ttc').textContent = fmt.format((ht + tva) * ratio);
    }

    function preview() {
        var mine = ++seq;
        state.textContent = 'Mise à jour…';
        var token = form.querySelector('input[name="_csrf_token"]');
        var meta = document.querySelector('meta[name="csrf-token"]');
        var headers = {};
        if (!token && meta) headers['X-CSRF-Token'] = meta.content;
        fetch(root.dataset.preview, { method: 'POST', body: new FormData(form), headers: headers, credentials: 'same-origin' })
            .then(function (r) {
                if (!r.ok) return r.text().then(function (t) { throw new Error(t || 'Aperçu indisponible'); });
                return r.blob();
            })
            .then(function (blob) {
                if (mine !== seq) return;
                var url = URL.createObjectURL(blob);
                frame.src = url + '#toolbar=0&view=FitH';
                if (lastUrl) URL.revokeObjectURL(lastUrl);
                lastUrl = url;
                state.textContent = 'À jour';
            })
            .catch(function (e) { if (mine === seq) state.textContent = String(e.message || e).slice(0, 120); });
    }

    function changed() {
        totals();
        clearTimeout(timer);
        timer = setTimeout(preview, 700);
    }

    function grow(el) { el.style.height = 'auto'; el.style.height = el.scrollHeight + 'px'; }

    document.getElementById('dv-add').addEventListener('click', function () {
        body.appendChild(tpl.content.cloneNode(true));
        body.lastElementChild.querySelector('textarea').focus();
        changed();
    });
    body.addEventListener('click', function (e) {
        var btn = e.target.closest('.ps-line-del');
        if (!btn) return;
        if (body.querySelectorAll('tr').length > 1) btn.closest('tr').remove();
        else btn.closest('tr').querySelectorAll('input, textarea').forEach(function (i) { i.value = i.name.indexOf('qty') > -1 ? '1' : ''; });
        changed();
    });
    form.addEventListener('input', function (e) {
        if (e.target.tagName === 'TEXTAREA' && e.target.closest('#dv-lines')) grow(e.target);
        changed();
    });
    form.addEventListener('change', changed);
    body.querySelectorAll('textarea').forEach(grow);
    totals();
    if (form.querySelector('fieldset').disabled) { frame.src = root.dataset.saved; state.textContent = 'Version enregistrée'; return; }
    preview();
})();
