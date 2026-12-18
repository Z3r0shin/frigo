// Keeps the bell badge in the header current: asks the server for the unread count every 60 s.
(function () {
  var badge = document.getElementById("bell-count");
  if (!badge) return;
  function refresh() {
    fetch("/cloche/compte/", { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (data) { if (data) badge.textContent = data.unread; })
      .catch(function () {});
  }
  setInterval(refresh, 60000);
})();
