// E-postbevakning. Varje .watch-ruta får väljare för orter, branscher och sökord, förifyllda från sidan
// (data-kind/data-key: ort, bransch eller myndighet). Valen skickas till https://api.vembudar.se/subscribe.
// Listan med orter och branscher kommer från /data/watch-options.json (skrivs av scripts/build_pages.py).
(function () {
  var ON = true;
  var API = 'https://api.vembudar.se';
  var test = /[?&]bevakning=test\b/.test(location.search);
  if (!ON && !test) return;

  var css = '.wpick{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 10px}' +
    '.wpick details{position:relative;flex:1 1 200px;min-width:0}' +
    '.wpick summary{list-style:none;cursor:pointer;display:flex;justify-content:space-between;align-items:center;gap:8px;padding:.5rem .7rem;border:1px solid var(--ring);border-radius:9px;background:var(--bg);color:var(--fg);font-size:.95rem}' +
    '.wpick summary::-webkit-details-marker{display:none}' +
    '.wpick summary small{opacity:.65;font-size:.8rem;margin-right:6px}' +
    '.wpick summary b{min-width:0;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:1;text-align:left}' +
    '.wpick summary:after{content:"\\25BE";opacity:.6}' +
    '.wpick .body{position:absolute;z-index:20;left:0;right:0;top:calc(100% + 4px);background:var(--bg);color:var(--fg);border:1px solid var(--ring);border-radius:10px;padding:8px;box-shadow:0 8px 24px rgba(0,0,0,.15)}' +
    '.wpick .body input[type=search]{width:100%;box-sizing:border-box;font:inherit;padding:.45rem .6rem;border:1px solid var(--ring);border-radius:8px;background:var(--bg);color:var(--fg);margin-bottom:6px}' +
    '.wpick .opts{max-height:260px;overflow:auto}' +
    '.wpick .opts label{display:flex;gap:8px;align-items:center;padding:6px 4px;font-size:.93rem;cursor:pointer;border-radius:6px}' +
    '.wpick .opts label:hover{background:rgba(127,127,127,.12)}' +
    '.wpick .clear{display:block;margin-top:6px;font:inherit;font-size:.85rem;background:none;border:0;padding:4px;color:inherit;text-decoration:underline;cursor:pointer}' +
    '.wpick .kw{flex:1 1 160px;font:inherit;padding:.5rem .7rem;border:1px solid var(--ring);border-radius:9px;background:var(--bg);color:var(--fg)}' +
    '.wpick .fixed{flex:1 1 100%;font-size:.92rem}';
  var st = document.createElement('style'); st.textContent = css; document.head.appendChild(st);

  var optsP = null;
  function options() {
    if (!optsP) optsP = fetch('/data/watch-options.json').then(function (r) { return r.json(); }).catch(function () { return { orter: [], branscher: [] }; });
    return optsP;
  }
  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }

  // En väljare med kryssrutor. items = [[nyckel, namn], ...]
  function picker(title, allText, items, searchable) {
    var d = document.createElement('details');
    d.innerHTML = '<summary><small>' + esc(title) + '</small><b></b></summary><div class="body">' +
      (searchable ? '<input type="search" placeholder="Sök ' + esc(title.toLowerCase()) + '" aria-label="Sök ' + esc(title.toLowerCase()) + '">' : '') +
      '<div class="opts">' + items.map(function (it) {
        return '<label><input type="checkbox" value="' + esc(it[0]) + '"> ' + esc(it[1]) + '</label>';
      }).join('') + '</div><button type="button" class="clear">' + esc(allText) + '</button></div>';
    var names = {}; items.forEach(function (it) { names[it[0]] = it[1]; });
    var boxes = [].slice.call(d.querySelectorAll('.opts input'));
    function sum() {
      var v = d.get();
      d.querySelector('b').textContent = !v.length ? allText : v.length <= 2 ? v.map(function (k) { return names[k]; }).join(', ') : v.length + ' valda';
    }
    d.get = function () { return boxes.filter(function (b) { return b.checked; }).map(function (b) { return b.value; }); };
    d.set = function (vals) { boxes.forEach(function (b) { b.checked = vals.indexOf(b.value) >= 0; }); sum(); };
    d.names = names;
    d.querySelector('.opts').addEventListener('change', sum);
    d.querySelector('.clear').addEventListener('click', function () { d.set([]); d.open = false; });
    var s = d.querySelector('input[type=search]');
    if (s) s.addEventListener('input', function () {
      var q = s.value.trim().toLowerCase();
      boxes.forEach(function (b) { b.parentNode.style.display = !q || names[b.value].toLowerCase().indexOf(q) >= 0 ? '' : 'none'; });
    });
    sum();
    return d;
  }

  function list(ks, names) {
    if (ks.length <= 1) return ks.map(function (k) { return names[k]; }).join('');
    return ks.slice(0, -1).map(function (k) { return names[k]; }).join(', ') + ' eller ' + names[ks[ks.length - 1]];
  }

  function setup(box, o) {
    var form = box.querySelector('form');
    if (!form || form.dataset.bound) return;
    form.dataset.bound = '1';
    var kind = box.dataset.kind, key = box.dataset.key;
    var wrap = document.createElement('div'); wrap.className = 'wpick';
    var ort = null, br, kw;
    if (kind === 'myndighet') {
      var fx = document.createElement('div'); fx.className = 'fixed';
      fx.innerHTML = 'Från <strong>' + esc(box.dataset.label || key) + '</strong>';
      wrap.appendChild(fx);
    } else {
      ort = picker('Ort', 'Alla orter', o.orter, true); wrap.appendChild(ort);
    }
    br = picker('Bransch', 'Alla branscher', o.branscher, false); wrap.appendChild(br);
    kw = document.createElement('input'); kw.className = 'kw'; kw.type = 'text'; kw.placeholder = 'Sökord (valfritt), t.ex. städ'; kw.setAttribute('aria-label', 'Sökord');
    wrap.appendChild(kw);
    form.parentNode.insertBefore(wrap, form);
    if (kind === 'ort' && ort) ort.set([key]);
    if (kind === 'bransch') br.set([key]);
    // Stäng en öppen lista när man klickar utanför den.
    document.addEventListener('click', function (e) { [ort, br].forEach(function (d) { if (d && d.open && !d.contains(e.target)) d.open = false; }); });
    // Startsidan förifyller rutan med sina filter (assets/app.js).
    box.vbSet = function (f) {
      if (ort) ort.set(f.ort ? [f.ort] : []);
      br.set(f.bransch ? [f.bransch] : []);
      kw.value = f.q || '';
    };
    if (box.vbPending) box.vbSet(box.vbPending);

    form.addEventListener('submit', function (e) {
      e.preventDefault();
      var btn = form.querySelector('button'), msg = box.querySelector('.msg');
      if (btn.disabled) return;
      var f = {}, parts = [];
      var os = ort ? ort.get() : [], bs = br.get(), q = kw.value.trim();
      if (kind === 'myndighet') { f.myndighet = key; parts.push('från ' + (box.dataset.label || key)); }
      if (os.length) { f.ort = os; parts.push('i ' + list(os, ort.names)); }
      if (bs.length) { f.bransch = bs; parts.push('inom ' + list(bs, br.names).toLowerCase()); }
      if (q) { f.q = q; parts.push('med "' + q + '" i rubriken'); }
      f.label = parts.join(', ');
      btn.disabled = true;
      msg.textContent = 'Skickar…';
      fetch(API + '/subscribe', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: form.email.value.trim(), filter: f, page: location.pathname })
      }).then(function (r) { return r.json().catch(function () { return {}; }); })
        .then(function (j) {
          msg.textContent = j.message || (j.ok ? 'Klart. Kolla din inkorg och bekräfta.' : 'Något gick fel, försök igen om en stund.');
          btn.disabled = !!j.ok;
        })
        .catch(function () { msg.textContent = 'Kunde inte nå servern, försök igen om en stund.'; btn.disabled = false; });
    });
  }

  function init() {
    var boxes = document.querySelectorAll('.watch');
    if (!boxes.length) return;
    [].forEach.call(boxes, function (b) { b.classList.add('on'); });
    options().then(function (o) { [].forEach.call(boxes, function (b) { setup(b, o); }); });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
