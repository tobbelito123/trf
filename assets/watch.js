// E-postbevakning. Rutorna (.watch) ligger i varje genererad sida men är dolda tills ON är sant.
// För att testa innan den är påslagen: lägg till ?bevakning=test i adressen.
(function () {
  var ON = false;
  var API = 'https://api.vembudar.se';
  var test = /[?&]bevakning=test\b/.test(location.search);
  if (!ON && !test) return;

  window.vbWatch = function (filter, email, msgEl, btn) {
    btn.disabled = true;
    msgEl.textContent = 'Skickar…';
    return fetch(API + '/subscribe', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email: email, filter: filter, page: location.pathname })
    }).then(function (r) { return r.json().catch(function () { return {}; }); })
      .then(function (j) {
        msgEl.textContent = j.message || (j.ok ? 'Klart. Kolla din inkorg och bekräfta.' : 'Något gick fel, försök igen om en stund.');
        btn.disabled = !!j.ok;
      })
      .catch(function () { msgEl.textContent = 'Kunde inte nå servern, försök igen om en stund.'; btn.disabled = false; });
  };

  function init() {
    document.querySelectorAll('.watch').forEach(function (box) {
      box.classList.add('on');
      var form = box.querySelector('form');
      if (!form || form.dataset.bound) return;
      form.dataset.bound = '1';
      form.addEventListener('submit', function (e) {
        e.preventDefault();
        var f = {};
        if (box.dataset.kind) f[box.dataset.kind] = box.dataset.key;
        if (box.dataset.label) f.label = box.dataset.label;
        window.vbWatch(f, form.email.value.trim(), box.querySelector('.msg'), form.querySelector('button'));
      });
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
