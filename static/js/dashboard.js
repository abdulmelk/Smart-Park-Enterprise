(function(){
  var node = document.getElementById('chart-data'); if (!node || !window.Chart) return;
  var d = JSON.parse(node.textContent), lang = document.documentElement.lang || 'en';
  var nf = new Intl.NumberFormat('en-US'), usdf = new Intl.NumberFormat('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2});
  var dayf = new Intl.DateTimeFormat(lang + '-u-nu-latn', {month: 'short', day: 'numeric'});
  var monf = new Intl.DateTimeFormat(lang + '-u-nu-latn', {month: 'short', year: '2-digit'});
  var fmtDay = function(s){ return dayf.format(new Date(s + 'T00:00:00')); }, fmtMon = function(s){ return monf.format(new Date(s + 'T00:00:00')); };
  var syp = lang === 'ar' ? 'ليرة سورية' : 'SYP', usd = lang === 'ar' ? 'دولار' : 'USD';
  function tip(series){ return {callbacks: {label: function(c){ return nf.format(c.parsed.y) + ' ' + syp + '  ≈  ' + usdf.format(Number(series.usd[c.dataIndex])) + ' ' + usd; }}}; }

  // UI 2.1: chart colors come from the CSS design tokens (--sp-chart-*), so charts follow the active theme.
  function tok(name){ return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }
  function fade(color){                       // same color with alpha 0 (gradient end stop)
    var hex = color.match(/^#([0-9a-f]{6})$/i);
    if (hex) { var n = parseInt(hex[1], 16); return 'rgba(' + (n >> 16) + ',' + ((n >> 8) & 255) + ',' + (n & 255) + ',0)'; }
    var rgb = color.match(/rgba?\(([^)]+)\)/);
    if (rgb) { var p = rgb[1].split(','); return 'rgba(' + p[0].trim() + ',' + p[1].trim() + ',' + p[2].trim() + ',0)'; }
    return color;
  }
  var charts = [];
  function buildCharts(){
    charts.forEach(function(c){ c.destroy(); }); charts = [];
    var tick = tok('--sp-chart-tick'), accent = tok('--sp-chart-accent'), occupancy = tok('--sp-chart-occupancy');
    Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
    Chart.defaults.color = tick;
    var grid = {color: tok('--sp-chart-grid')};
    var el = document.getElementById('cDaily');
    if (el) { var ctx = el.getContext('2d'), g = ctx.createLinearGradient(0, 0, 0, 260); g.addColorStop(0, tok('--sp-chart-accent-soft')); g.addColorStop(1, fade(accent));
      charts.push(new Chart(ctx, {type: 'line', data: {labels: d.daily.labels.map(fmtDay), datasets: [{data: d.daily.values.map(Number), borderColor: accent, backgroundColor: g, fill: true, tension: .3, pointRadius: d.daily.labels.length > 40 ? 0 : 3, borderWidth: 2}]},
        options: {maintainAspectRatio: false, plugins: {legend: {display: false}, tooltip: tip(d.daily)}, interaction: {intersect: false, mode: 'index'},
          scales: {x: {grid: {display: false}, ticks: {maxTicksLimit: 10}}, y: {beginAtZero: true, grid: grid, border: {display: false}, ticks: {callback: function(v){ return nf.format(v); }}}}}}));
    }
    el = document.getElementById('cMonthly');
    if (el) charts.push(new Chart(el, {type: 'bar', data: {labels: d.monthly.labels.map(fmtMon), datasets: [{data: d.monthly.values.map(Number), backgroundColor: accent, borderRadius: 8, maxBarThickness: 34}]},
        options: {maintainAspectRatio: false, plugins: {legend: {display: false}, tooltip: tip(d.monthly)}, scales: {x: {grid: {display: false}}, y: {beginAtZero: true, grid: grid, border: {display: false}, ticks: {callback: function(v){ return nf.format(v); }}}}}}));
    el = document.getElementById('cOcc');
    if (el) charts.push(new Chart(el, {type: 'bar', data: {labels: d.occupancy.labels, datasets: [{data: d.occupancy.values, backgroundColor: occupancy, borderRadius: 8, maxBarThickness: 26}]},
        options: {indexAxis: 'y', maintainAspectRatio: false, plugins: {legend: {display: false}, tooltip: {callbacks: {label: function(c){ return c.parsed.x + '%'; }}}}, scales: {x: {min: 0, max: 100, grid: grid, ticks: {callback: function(v){ return v + '%'; }}}, y: {grid: {display: false}}}}}));
    el = document.getElementById('cDist');
    if (el) charts.push(new Chart(el, {type: 'doughnut', data: {labels: d.distribution.labels, datasets: [{data: d.distribution.values,
        backgroundColor: [tok('--sp-chart-available'), tok('--sp-chart-occupied'), tok('--sp-chart-reserved'), tok('--sp-chart-maintenance')], borderWidth: 0}]},
        options: {maintainAspectRatio: false, cutout: '66%', plugins: {legend: {position: 'bottom', labels: {usePointStyle: true, boxWidth: 8}}}}}));
  }
  buildCharts();
  document.addEventListener('sp:themechange', buildCharts);   // rebuild with the new theme's tokens — no page reload
})();
