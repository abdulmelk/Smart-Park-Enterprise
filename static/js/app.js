(function(){
  var modalEl = document.getElementById('confirmModal'), modal = modalEl && window.bootstrap ? new bootstrap.Modal(modalEl) : null, pending = null;

  // Styled confirmation dialog for any <form data-confirm="...">; falls back to window.confirm when the modal is missing.
  document.addEventListener('submit', function(e){
    var f = e.target, msg = f.getAttribute('data-confirm');
    if (msg && f.dataset.confirmed !== '1') {
      e.preventDefault();
      if (!modal) { if (window.confirm(msg)) { f.dataset.confirmed = '1'; f.submit(); } return; }
      pending = {form: f, submitter: e.submitter || null};
      document.getElementById('confirmMessage').textContent = msg;
      var danger = f.getAttribute('data-confirm-style') === 'danger';
      document.getElementById('confirmOk').className = 'btn ' + (danger ? 'btn-danger' : 'btn-primary');
      document.getElementById('confirmIcon').className = 'stat-icon ' + (danger ? 'tone-danger' : 'tone-warning');
      modal.show(); return;
    }
    var b = f.querySelector('button[type=submit]:not([data-no-loading])');   // loading state
    if (b && !b.disabled) {
      setTimeout(function(){ b.disabled = true; b.insertAdjacentHTML('afterbegin', '<span class="spinner-border spinner-border-sm me-1 ms-1" role="status" aria-hidden="true"></span>'); }, 0);
    }
  });
  var ok = document.getElementById('confirmOk');
  if (ok) ok.addEventListener('click', function(){
    if (!pending) return; var f = pending.form; f.dataset.confirmed = '1'; modal.hide();
    if (f.requestSubmit) { try { f.requestSubmit(pending.submitter); } catch (err) { f.submit(); } } else { f.submit(); }
    pending = null;
  });
  if (modalEl) modalEl.addEventListener('hidden.bs.modal', function(){ pending = null; });

  document.querySelectorAll('.alert-dismissible[data-autoclose]').forEach(function(a){ setTimeout(function(){ a.classList.remove('show'); a.remove(); }, 6000); });
  // auto-submit filter forms when a select/date filter changes (list pages; the dashboard uses the same hook)
  document.querySelectorAll('[data-autosubmit]').forEach(function(el){ el.addEventListener('change', function(){ el.form.submit(); }); });
  document.querySelectorAll('.sp-nav .nav-link.active').forEach(function(a){ a.setAttribute('aria-current', 'page'); });

  var shell = document.querySelector('.sp-shell'), btn = document.getElementById('spCollapse');
  try { if (shell && localStorage.getItem('sp-collapsed') === '1') shell.classList.add('collapsed'); } catch(e){}
  if (btn && shell) btn.addEventListener('click', function(){
    shell.classList.toggle('collapsed');
    try { localStorage.setItem('sp-collapsed', shell.classList.contains('collapsed') ? '1' : '0'); } catch(e){}
  });

  // Theme toggle (UI 1.3): flips data-bs-theme, persists to localStorage, and notifies listeners (charts in UI 1.5).
  var themeBtn = document.getElementById('themeToggle');
  if (themeBtn) {
    var themeIcon = themeBtn.querySelector('i');
    var syncThemeBtn = function(t){
      themeBtn.setAttribute('aria-pressed', t === 'dark' ? 'true' : 'false');
      if (themeIcon) themeIcon.className = t === 'dark' ? 'bi bi-sun' : 'bi bi-moon-stars';
    };
    syncThemeBtn(document.documentElement.getAttribute('data-bs-theme'));
    themeBtn.addEventListener('click', function(){
      var next = document.documentElement.getAttribute('data-bs-theme') === 'dark' ? 'light' : 'dark';
      document.documentElement.setAttribute('data-bs-theme', next);
      try { localStorage.setItem('sp-theme', next); } catch(e){}
      syncThemeBtn(next);
      document.dispatchEvent(new CustomEvent('sp:themechange', {detail: {theme: next}}));
    });
  }
})();
