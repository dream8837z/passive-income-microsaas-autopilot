/* WealthStack shared page script: theme toggle, nav scroll, toast, copy, calculators, GA4 events (plan 3.3, R-13). */
(function () {
  'use strict';
  var doc = document, root = doc.documentElement;
  function track(name, params) { if (typeof window.gtag === 'function') window.gtag('event', name, params || {}); }
  window.wsTrack = track;

  // theme: saved value > prefers-color-scheme > light (plan 3.3)
  var tb = doc.querySelector('.theme-toggle');
  if (tb) {
    var saved = null;
    try { saved = localStorage.getItem('ygg-theme'); } catch (e) {}
    var sys = window.matchMedia && matchMedia('(prefers-color-scheme:dark)').matches ? 'dark' : 'light';
    tb.setAttribute('aria-pressed', String((saved || sys) === 'dark'));
    tb.addEventListener('click', function () {
      var next = tb.getAttribute('aria-pressed') === 'true' ? 'light' : 'dark';
      root.setAttribute('data-theme', next);
      tb.setAttribute('aria-pressed', String(next === 'dark'));
      try { localStorage.setItem('ygg-theme', next); } catch (e) {}
    });
  }

  // header nav: current link into view, fade removed at the end
  var nav = doc.querySelector('.ygg-nav');
  if (nav) {
    var cur = nav.querySelector('a[aria-current]');
    if (cur && nav.scrollWidth > nav.clientWidth) {
      var nr = nav.getBoundingClientRect(), r = cur.getBoundingClientRect();
      nav.scrollLeft += (r.left - nr.left) - Math.max(0, (nr.width - r.width) / 2);
    }
    var endCheck = function () { nav.classList.toggle('is-end', nav.scrollLeft + nav.clientWidth >= nav.scrollWidth - 2); };
    nav.addEventListener('scroll', endCheck, { passive: true });
    endCheck();
  }

  // toast (role=status, 2 s)
  var toast = doc.getElementById('toast'), timer = 0;
  function say(msg) {
    if (!toast) return;
    toast.textContent = msg; toast.hidden = false;
    clearTimeout(timer); timer = setTimeout(function () { toast.hidden = true; }, 2000);
  }
  window.wsToast = say;
  window.wsCopy = function (text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text).then(function () { say('Copied.'); }, function () { say('Copy failed. Select the text and copy it manually.'); });
    }
    say('Copy failed. Select the text and copy it manually.');
    return Promise.resolve();
  };

  doc.addEventListener('click', function (ev) {
    var t = ev.target.closest ? ev.target.closest('a') : null;
    if (!t) return;
    if (t.closest('.ygg-nav,.ygg-subnav')) track('nav_click', { label: t.textContent.trim(), area: t.closest('.ygg-nav') ? 'header' : 'subnav' });
    else if (t.classList.contains('card')) track('card_click', { slug: (t.getAttribute('href') || '').replace(/\/$/, '').split('/').pop() });
    else if (t.closest('.aff-box')) track('aff_click', { placement: 'page', category: t.closest('.aff-box').getAttribute('data-aff-category') || '', page_type: doc.body.getAttribute('data-page-type') || '' });
  });

  // R-08 ad slot: mirror the unit's data-ad-status onto .ad-slot (filled -> label shown, related hidden)
  var slot = doc.querySelector('.ad-slot'), unit = slot && slot.querySelector('ins.adsbygoogle');
  if (unit && window.MutationObserver) {
    var sync = function () { var st = unit.getAttribute('data-ad-status'); if (st) slot.setAttribute('data-ad-status', st); };
    new MutationObserver(sync).observe(unit, { attributes: true, attributeFilter: ['data-ad-status'] });
    sync();
  }

  // R-08 anchor: a bottom-fixed ad (or the 100px test stub) never covers the focused control
  function anchorH() {
    var h = 0, els = doc.querySelectorAll('ins.adsbygoogle[data-anchor-status="displayed"],[data-ygg-stub="anchor"]');
    for (var i = 0; i < els.length; i++) {
      var r = els[i].getBoundingClientRect();
      if (r.height > 0 && r.bottom >= window.innerHeight - 1) h = Math.max(h, window.innerHeight - r.top);
    }
    return h;
  }
  doc.addEventListener('focusin', function (ev) {
    var el = ev.target;
    if (!el || !el.getBoundingClientRect || el === doc.body) return;
    var fix = function () {
      var h = anchorH();
      if (!h) return;
      var r = el.getBoundingClientRect(), limit = window.innerHeight - h - 8;
      if (r.bottom > limit) window.scrollBy(0, r.bottom - limit);
    };
    fix();
    (window.requestAnimationFrame || setTimeout)(fix);
  });

  // ---------------------------------------------------------------- calculators (.calc[data-calc])
  function digits(s) { return (s.match(/\d/g) || []).length; }
  function normalize(raw, decimal) {
    var s = String(raw).replace(/[０-９]/g, function (c) { return String.fromCharCode(c.charCodeAt(0) - 0xFEE0); });
    s = s.replace(/[,\s$%]/g, '');
    if (decimal) {
      var i = s.indexOf('.');
      s = s.replace(/[^\d.]/g, '');
      if (i >= 0) { var j = s.indexOf('.'); s = s.slice(0, j + 1) + s.slice(j + 1).replace(/\./g, ''); }
    } else {
      s = s.replace(/\D/g, '');
    }
    return s;
  }
  function group(s) {
    var parts = s.split('.');
    parts[0] = parts[0].replace(/^0+(?=\d)/, '').replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    return parts.join('.');
  }
  function usd(n, cents) {
    var neg = n < 0; n = Math.abs(n);
    var s = cents ? n.toFixed(2) : String(Math.round(n));
    return (neg ? '-$' : '$') + group(s);
  }
  var FORMULAS = {
    hysa: function (v) {
      var gross = v.amount * v.apy / 100, net = gross * (1 - v.tax / 100);
      var bal = v.amount * Math.pow(1 + (v.apy / 100) * (1 - v.tax / 100), 5);
      return { main: usd(net, true), say: 'After-tax interest in year 1 is ' + usd(net, true) + '.',
        rows: [['Interest before tax, year 1', usd(gross, true)], ['Tax at ' + v.tax + '%', usd(gross - net, true)],
          ['After-tax interest per month', usd(net / 12, true)], ['Balance after 5 years, after tax', usd(bal)]] };
    },
    dividend: function (v) {
      var annual = v.income * 12, net = (v.yld / 100) * (1 - v.tax / 100);
      var cap = net > 0 ? annual / net : 0;
      return { main: usd(cap), say: 'You need about ' + usd(cap) + ' invested.',
        rows: [['After-tax income per year', usd(annual)], ['Dividends before tax', usd(cap * v.yld / 100)],
          ['After-tax income per week', usd(annual / 52, true)]] };
    },
    saas: function (v) {
      var subs = Math.ceil(v.target / v.price), churn = v.churn / 100;
      return { main: String(subs), say: 'You need ' + subs + ' paying subscribers.',
        rows: [['Monthly revenue at that count', usd(subs * v.price)], ['Revenue per year', usd(subs * v.price * 12)],
          ['New subscribers each month to replace churn', String(Math.max(1, Math.ceil(subs * churn)))],
          ['Average revenue per customer (lifetime)', churn > 0 ? usd(v.price / churn) : '-']] };
    }
  };
  Array.prototype.forEach.call(doc.querySelectorAll('.calc[data-calc]'), function (form) {
    var kind = form.getAttribute('data-calc'), f = FORMULAS[kind];
    if (!f) return;
    var inputs = form.querySelectorAll('input[data-k]');
    var mainEl = doc.getElementById(form.getAttribute('data-main'));
    var rowsEl = doc.getElementById(form.getAttribute('data-rows'));
    var live = doc.getElementById(form.getAttribute('data-live'));
    var liveTimer = 0, done = false;
    function valid(inp) {
      var n = parseFloat(normalize(inp.value, inp.inputMode === 'decimal'));
      var max = parseFloat(inp.getAttribute('data-max') || '1e12');
      var min0 = inp.hasAttribute('data-allow-zero');
      return isFinite(n) && (min0 ? n >= 0 : n > 0) && n <= max;
    }
    function showErr(inp, on) {
      var err = doc.getElementById(inp.id + '-err');
      if (!err) return;
      err.hidden = !on;
      if (on) { inp.setAttribute('aria-invalid', 'true'); inp.setAttribute('aria-describedby', inp.id + '-hint ' + inp.id + '-err'); }
      else { inp.removeAttribute('aria-invalid'); inp.setAttribute('aria-describedby', inp.id + '-hint'); }
    }
    function compute() {
      var v = {}, ok = true;
      Array.prototype.forEach.call(inputs, function (inp) {
        if (!valid(inp)) { ok = false; return; }
        v[inp.getAttribute('data-k')] = parseFloat(normalize(inp.value, inp.inputMode === 'decimal'));
      });
      if (!ok) return;
      var out = f(v);
      mainEl.textContent = out.main;
      if (rowsEl) {
        rowsEl.replaceChildren.apply(rowsEl, out.rows.map(function (r) {
          var tr = doc.createElement('tr'), th = doc.createElement('th'), td = doc.createElement('td');
          th.scope = 'row'; th.textContent = r[0]; td.className = 'num'; td.textContent = r[1];
          tr.append(th, td); return tr;
        }));
      }
      clearTimeout(liveTimer);
      liveTimer = setTimeout(function () {
        if (live) live.textContent = out.say;
        if (!done) { done = true; track('calc_complete', { calc_id: kind, category: form.getAttribute('data-section') || kind }); }
      }, 600);
    }
    Array.prototype.forEach.call(inputs, function (inp) {
      inp.addEventListener('input', function () {
        var dec = inp.inputMode === 'decimal';
        var right = digits(inp.value.slice(inp.selectionEnd || inp.value.length));
        var clean = normalize(inp.value, dec), shown = dec ? clean : group(clean);
        if (shown !== inp.value) {
          inp.value = shown;
          var pos = shown.length, seen = 0;
          while (pos > 0 && seen < right) { pos--; if (/\d/.test(shown[pos])) seen++; }
          try { inp.setSelectionRange(pos, pos); } catch (e) {}
        }
        if (valid(inp)) showErr(inp, false);
        compute();
      });
      inp.addEventListener('blur', function () { showErr(inp, !valid(inp)); });
      inp.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); showErr(inp, !valid(inp)); compute(); } });
    });
    Array.prototype.forEach.call(form.querySelectorAll('.chip[data-set]'), function (chip) {
      chip.addEventListener('click', function () {
        var inp = doc.getElementById(chip.getAttribute('data-for'));
        if (!inp) return;
        inp.value = group(chip.getAttribute('data-set'));
        showErr(inp, false); compute(); inp.focus();
      });
    });
    form.addEventListener('submit', function (e) { e.preventDefault(); compute(); });
  });
})();
