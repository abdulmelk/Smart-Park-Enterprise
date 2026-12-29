(function(){
  var form = document.getElementById('entryForm'); if (!form) return;
  var btn = document.getElementById('entrySubmit'), box = document.getElementById('entrySummary'), sp = document.getElementById('sumSpace'), st = document.getElementById('sumStatus');
  function sync(){ var r = form.querySelector('input[name=parking_space]:checked'); btn.disabled = !r; box.classList.toggle('d-none', !r);
    if (r) { sp.textContent = r.dataset.label; st.textContent = r.dataset.status; } }
  form.addEventListener('change', sync); sync();
})();
