/* Aperçu des signatures d'e-mail (20/12/2026) : mis à jour pendant la saisie, photo choisie affichée avant
   l'enregistrement. Même rendu que le bas des e-mails d'INES (utils/email_wrapper.py). */
(function () {
    document.querySelectorAll('.ps-sigform').forEach(function (form) {
        var prev = form.querySelector('.ps-sigprev');
        if (!prev) return;
        function val(n) { var el = form.elements[n]; return el ? el.value.trim() : ''; }
        function set(key, text) { var el = prev.querySelector('[data-p="' + key + '"]'); if (el) el.textContent = text; }
        function update() {
            set('full_name', val('full_name'));
            set('sub', [val('job_title'), val('company')].filter(Boolean).join(' — '));
            set('contact', [val('phone'), val('email'), val('website')].filter(Boolean).join(' · '));
            var color = val('accent_color') || '#0e7490';
            prev.querySelectorAll('[data-p="cta"]').forEach(function (el) { el.style.background = color; });
            prev.querySelectorAll('[data-p="brand"]').forEach(function (el) { el.style.color = color; });
        }
        form.addEventListener('input', update);
        var file = form.elements.photo;
        if (file) file.addEventListener('change', function () {
            var box = prev.querySelector('[data-p="photo"]');
            if (!box || !file.files[0]) return;
            var img = document.createElement('img');
            img.alt = '';
            img.src = URL.createObjectURL(file.files[0]);
            box.replaceChildren(img);
            box.classList.remove('is-empty');
        });
    });
})();
