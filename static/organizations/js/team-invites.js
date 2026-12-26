/* Invitations page: every button names the endpoint it posts to; the page then reloads, or opens the team you joined. */
(function () {
  'use strict';
  var root = document.querySelector('[data-invites]'); if (!root) return;
  root.addEventListener('click', function (e) {
    var b = e.target.closest('[data-post]'); if (!b) return;
    var row = b.closest('li'), all = row.querySelectorAll('button');
    all.forEach(function (x) { x.disabled = true; });
    fetch(b.dataset.post, { method: 'POST', credentials: 'same-origin', headers: { 'X-CSRFToken': root.dataset.csrf, 'Content-Type': 'application/json' }, body: '{}' })
      .then(function (r) { return r.json().catch(function () { return {}; }).then(function (d) { if (!r.ok) throw new Error(d.safe_message || d.error || d.message || 'Something went wrong. Try again.'); return d; }); })
      .then(function (d) {
        var url = b.dataset.go && ((d.data && d.data.team_url) || d.team_url || b.dataset.go);
        if (url) location.href = url; else location.reload();
      }, function (err) {
        all.forEach(function (x) { x.disabled = false; });
        window.DCToast ? window.DCToast.show(err.message, 'error') : alert(err.message);
      });
  });
})();
