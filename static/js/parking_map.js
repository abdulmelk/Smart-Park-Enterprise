(function(){
  var panelEl = document.getElementById('spacePanel'); if (!panelEl) return;
  var panel = new bootstrap.Offcanvas(panelEl), rowsEl = document.getElementById('spacePanelRows'), actEl = document.getElementById('spacePanelActions'),
      titleEl = document.getElementById('spacePanelTitle'), statusEl = document.getElementById('spacePanelStatus'), errEl = document.getElementById('spacePanelError');
  document.querySelectorAll('.space-tile').forEach(function(t){
    t.addEventListener('click', function(){
      document.querySelectorAll('.space-tile.selected').forEach(function(s){ s.classList.remove('selected'); }); t.classList.add('selected');
      rowsEl.textContent = ''; actEl.textContent = ''; statusEl.textContent = ''; errEl.classList.add('d-none'); titleEl.textContent = '…'; panel.show();
      fetch(t.dataset.url, {headers: {'X-Requested-With': 'XMLHttpRequest'}, credentials: 'same-origin'}).then(function(r){ if (!r.ok) throw new Error(r.status); return r.json(); }).then(function(d){
        titleEl.textContent = d.title;
        var badge = document.createElement('span'); badge.className = 'space-badge st-' + d.status; badge.textContent = d.rows[5] ? d.rows[5][1] : d.status; statusEl.appendChild(badge);
        d.rows.forEach(function(r){ var dt = document.createElement('dt'); dt.className = 'col-5 text-muted fw-normal'; dt.textContent = r[0]; var dd = document.createElement('dd'); dd.className = 'col-7'; dd.textContent = r[1]; rowsEl.appendChild(dt); rowsEl.appendChild(dd); });
        d.actions.forEach(function(a){ var l = document.createElement('a'); l.className = 'btn btn-' + a.css; l.href = a.url; l.textContent = a.label; actEl.appendChild(l); });
      }).catch(function(){ titleEl.textContent = ''; errEl.classList.remove('d-none'); });
    });
  });
  document.querySelectorAll('#mapLegend .legend-chip').forEach(function(chip){
    chip.addEventListener('click', function(){
      document.querySelectorAll('#mapLegend .legend-chip').forEach(function(c){ c.classList.remove('active'); }); chip.classList.add('active');
      var f = chip.dataset.filter;
      document.querySelectorAll('.space-tile').forEach(function(t){ t.classList.toggle('dim', f !== 'all' && t.dataset.status !== f); });
    });
  });
})();
