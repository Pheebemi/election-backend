/* The big screens: projector (/present) and TVs (/present/wall). Plain old
   JavaScript, because smart TVs run browsers from several years ago.

   Every 30 s the page fetches itself and copies the new numbers into the parts
   marked data-live, in place: bars slide, changed numbers are marked for a
   moment, and the slide on screen (or a pause) is never disturbed. */
(function () {
  'use strict';
  var SLIDE_MS = 10000, DATA_MS = 30000, RETRY_MS = 10000, GIVE_UP_MS = 20000;
  var root = document.querySelector('[data-present]');
  var timer = root.querySelector('[data-timer]');
  var pauseButton = root.querySelector('[data-pause]');
  var index = 0, paused = false, next = null;

  function each(list, fn) { Array.prototype.forEach.call(list, fn); }

  /* ---- Slides (projector only) ---- */
  function slides() { return root.querySelectorAll('[data-slide]'); }
  function show(i) {
    var all = slides();
    if (!all.length) return;
    index = (i + all.length) % all.length;
    each(all, function (s, n) { s.hidden = n !== index; });
    timer.style.animation = 'none'; void timer.offsetWidth; timer.style.animation = '';
    timer.hidden = paused;
    clearTimeout(next);
    if (!paused) next = setTimeout(function () { show(index + 1); }, SLIDE_MS);
  }
  function togglePause() {
    paused = !paused;
    root.querySelector('[data-icon-pause]').hidden = paused;
    root.querySelector('[data-icon-play]').hidden = !paused;
    pauseButton.setAttribute('aria-label', paused ? 'Play' : 'Pause');
    show(index);
    refresh();
  }

  /* ---- Full screen, and buttons that hide themselves ---- */
  function fullscreen() {
    var el = document.documentElement, on = document.fullscreenElement || document.webkitFullscreenElement;
    var go = on ? (document.exitFullscreen || document.webkitExitFullscreen) : (el.requestFullscreen || el.webkitRequestFullscreen);
    var done = go && go.call(on ? document : el);
    if (done && done.catch) done.catch(function () {});
  }
  var hide = null;
  function wake() {
    root.classList.add('is-awake');
    clearTimeout(hide);
    hide = setTimeout(function () { root.classList.remove('is-awake'); }, 3000);
  }
  root.querySelector('[data-full]').addEventListener('click', fullscreen);
  if (pauseButton) pauseButton.addEventListener('click', togglePause);
  root.addEventListener('mousemove', wake);
  root.addEventListener('focusin', wake);
  window.addEventListener('keydown', function (e) {
    if (e.key === 'f' || e.key === 'F') fullscreen();
    if (!pauseButton) return;
    if (e.key === 'ArrowRight') show(index + 1);
    else if (e.key === 'ArrowLeft') show(index - 1);
    else if (e.key === ' ') { e.preventDefault(); togglePause(); }
  });

  /* ---- Live numbers ---- */
  function mark(el) {
    el.classList.remove('is-new'); void el.offsetWidth; el.classList.add('is-new');
    setTimeout(function () { el.classList.remove('is-new'); }, 5200);
  }
  // When a party overtakes another, move its row first, so only numbers that changed get marked.
  function reorder(a, b) {
    each(b.children, function (n, i) {
      var key = n.getAttribute('data-key'), here = a.children[i], match = null;
      if (!key || !here || here.getAttribute('data-key') === key) return;
      each(a.children, function (m) { if (m.getAttribute('data-key') === key) match = m; });
      if (!match) return;
      var hole = document.createTextNode('');
      a.replaceChild(hole, match); a.replaceChild(match, here); a.replaceChild(here, hole);
    });
  }
  // Make ``a`` (on screen) the same as ``b`` (just fetched) without rebuilding it.
  function sync(a, b) {
    if (a.nodeType !== b.nodeType || a.nodeName !== b.nodeName) {
      a.parentNode.replaceChild(document.importNode(b, true), a);
      return;
    }
    if (a.nodeType === 3) {
      if (a.nodeValue !== b.nodeValue) {
        a.nodeValue = b.nodeValue;
        if (a.parentNode.hasAttribute('data-n')) mark(a.parentNode);
      }
      return;
    }
    if (a.nodeType !== 1) return;
    var slide = a.hasAttribute('data-slide');
    each(b.attributes, function (t) {
      if (slide && t.name === 'hidden') return;
      if (a.getAttribute(t.name) !== t.value) a.setAttribute(t.name, t.value);
    });
    each(Array.prototype.slice.call(a.attributes), function (t) {
      if (!b.hasAttribute(t.name) && !(slide && t.name === 'hidden')) a.removeAttribute(t.name);
    });
    reorder(a, b);
    var now = Array.prototype.slice.call(a.childNodes), fresh = Array.prototype.slice.call(b.childNodes);
    if (now.length === fresh.length) {
      now.forEach(function (n, i) { sync(n, fresh[i]); });
    } else {
      now.forEach(function (n) { a.removeChild(n); });
      fresh.forEach(function (n) { a.appendChild(document.importNode(n, true)); });
    }
  }

  // The ticker takes its new reports when it comes round again, not under people's eyes.
  var ticker = root.querySelector('[data-ticker]'), tickerNext = null;
  function takeTicker() { if (tickerNext) { sync(ticker, tickerNext); tickerNext = null; } }
  ticker.addEventListener('animationiteration', takeTicker);

  var busy = false, lastGood = Date.now(), poll = null;
  function lost() {
    if (Date.now() - lastGood < DATA_MS + GIVE_UP_MS) return;
    var status = root.querySelector('[data-status]');
    status.classList.add('is-lost');
    status.querySelector('span').textContent = 'No connection. Results from ' + status.getAttribute('data-time');
  }
  function refresh() {
    if (busy) return;
    busy = true;
    clearTimeout(poll);
    var ok = false;
    fetch(window.location.pathname + window.location.search, { credentials: 'same-origin', cache: 'no-store' })
      .then(function (r) { return r.ok ? r.text() : null; })
      .then(function (html) {
        var doc = html && new DOMParser().parseFromString(html, 'text/html');
        var page = doc && doc.querySelector('[data-present]');
        if (!page) return;
        // The site was updated with a new layout: load it properly.
        if (page.getAttribute('data-layout') !== root.getAttribute('data-layout')) { window.location.reload(); return; }
        each(root.querySelectorAll('[data-live]'), function (el) {
          var fresh = page.querySelector('[data-live="' + el.getAttribute('data-live') + '"]');
          if (fresh) sync(el, fresh);
        });
        tickerNext = page.querySelector('[data-ticker]');
        if (!ticker.querySelector('.ticker-strip')) takeTicker();
        ok = true; lastGood = Date.now();
      })
      .catch(function () { /* keep the last good numbers */ })
      .then(function () {
        busy = false;
        if (!ok) lost();
        poll = setTimeout(refresh, ok ? DATA_MS : RETRY_MS);
      });
  }
  poll = setTimeout(refresh, DATA_MS);
  document.addEventListener('visibilitychange', function () { if (!document.hidden) refresh(); });
  window.addEventListener('online', refresh);

  show(0);
  wake();
})();
