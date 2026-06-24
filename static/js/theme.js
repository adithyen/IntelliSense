// theme.js — Dark/Light mode toggle
function toggleThemeJS() {
  fetch('/api/theme', {method:'POST'})
    .then(r => r.json())
    .then(d => {
      document.documentElement.setAttribute('data-theme', d.theme);
      document.body.setAttribute('data-theme', d.theme);
      const btn = document.getElementById('themeToggleBtn');
      if(btn) btn.textContent = d.theme === 'dark' ? '☀' : '☾';
    });
}
