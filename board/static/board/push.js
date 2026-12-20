// Bell badge, service worker, push subscription. No framework.
(function () {
  var badge = document.getElementById("bell-count");
  var supported = "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;

  function cookie(name) {
    var m = document.cookie.match("(?:^|; )" + name + "=([^;]*)");
    return m ? decodeURIComponent(m[1]) : "";
  }
  function postJson(url, data) {
    return fetch(url, {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": cookie("csrftoken") },
      body: JSON.stringify(data)
    });
  }
  function show(id, on) { var e = document.getElementById(id); if (e) e.hidden = !on; }
  function toKey(base64url) {
    var pad = "=".repeat((4 - (base64url.length % 4)) % 4);
    var raw = atob((base64url + pad).replace(/-/g, "+").replace(/_/g, "/"));
    var out = new Uint8Array(raw.length);
    for (var i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
    return out;
  }

  // Theme switch: system, light or dark, remembered on this device.
  (function () {
    var buttons = document.querySelectorAll("[data-theme-choice]");
    function current() { return document.documentElement.dataset.theme || "system"; }
    function mark() { buttons.forEach(function (b) { b.setAttribute("aria-pressed", String(b.dataset.themeChoice === current())); }); }
    buttons.forEach(function (b) {
      b.addEventListener("click", function () {
        var choice = b.dataset.themeChoice;
        if (choice === "system") delete document.documentElement.dataset.theme;
        else document.documentElement.dataset.theme = choice;
        try { if (choice === "system") localStorage.removeItem("theme"); else localStorage.setItem("theme", choice); } catch (e) {}
        mark();
      });
    });
    mark();
  })();

  // The passkey library names no device and does not redraw the list: reload once a device is added.
  document.addEventListener("otp_webauthn.register_complete", function () { window.location.reload(); });

  // Closes this device's shown notifications: all of them once nothing is unread; at page load, also those of the
  // note just opened (the server read them). Never later by address: a new comment on an open page is not seen yet.
  function tidyTray(unread, atLoad) {
    if (!("serviceWorker" in navigator)) return;
    navigator.serviceWorker.getRegistration().then(function (reg) {
      if (!reg || !reg.getNotifications) return;
      return reg.getNotifications().then(function (list) {
        list.forEach(function (n) {
          if (unread === 0 || (atLoad && n.data && n.data.url === window.location.pathname)) n.close();
        });
      });
    }).catch(function () {});
  }

  if (badge) {
    var setBadge = function (unread) {
      badge.textContent = unread;
      badge.classList.toggle("zero", !unread);
      tidyTray(unread, false);
    };
    var refresh = function () {
      fetch("/cloche/compte/", { credentials: "same-origin", headers: { Accept: "application/json" } })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (data) { if (data) setBadge(data.unread); })
        .catch(function () {});
    };
    tidyTray(parseInt(badge.textContent, 10) || 0, true);
    setInterval(refresh, 60000);
    document.addEventListener("visibilitychange", function () { if (document.visibilityState === "visible") refresh(); });
  }

  var button = document.getElementById("push-enable");
  if (!supported) {
    if (button) button.hidden = true;
    show("push-unsupported", true);
    return;
  }

  function fillEndpoint(subscription) {
    var fields = document.querySelectorAll('input[name="push_endpoint"]');
    for (var i = 0; i < fields.length; i++) fields[i].value = subscription ? subscription.endpoint : "";
  }

  function showState(subscription, mine) {
    if (!button) return;
    var active = !!(subscription && mine);
    button.hidden = active;
    show("push-active", active);
    show("push-denied", !active && Notification.permission === "denied");
  }

  function check(registration) {
    return registration.pushManager.getSubscription().then(function (subscription) {
      fillEndpoint(subscription);
      if (!subscription || !badge) { showState(subscription, false); return; }
      // Signed in: have the server drop this device's subscription if it belongs to another account.
      return postJson("/push/verifier/", { endpoint: subscription.endpoint })
        .then(function (r) { return r.ok ? r.json() : { mine: false }; })
        .then(function (data) { showState(subscription, data.mine); });
    });
  }

  function enable(registration) {
    button.disabled = true;
    show("push-failed", false);
    function fail() { show("push-failed", true); }
    Notification.requestPermission().then(function (permission) {
      if (permission !== "granted") { show("push-denied", permission === "denied"); return fail(); }
      return fetch("/push/cle/", { credentials: "same-origin" })
        .then(function (r) { if (!r.ok) throw new Error("key"); return r.json(); })
        .then(function (data) {
          return registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: toKey(data.key) });
        })
        .then(function (subscription) {
          var json = subscription.toJSON();
          return postJson("/push/abonner/", { endpoint: json.endpoint, keys: json.keys })
            .then(function (r) {
              if (!r.ok) return fail();
              fillEndpoint(subscription);
              showState(subscription, true);
            });
        });
    }).catch(fail).then(function () { button.disabled = false; });
  }

  navigator.serviceWorker.register("/sw.js", { scope: "/" }).then(function () {
    return navigator.serviceWorker.ready;
  }).then(function (registration) {
    if (button) button.addEventListener("click", function () { enable(registration); });
    return check(registration);
  }).catch(function () {});
})();

// The note form: « Privé » means nothing on a note between the parents (kids never see those), so hide it then.
(function () {
  var data = document.getElementById("parent-ids");
  var pour = document.getElementById("id_recipient");
  var privateRow = document.querySelector(".field-private");
  if (!data || !pour || !privateRow) return;
  var parents = JSON.parse(data.textContent).map(String);
  function sync() { privateRow.hidden = parents.indexOf(pour.value) !== -1; }
  pour.addEventListener("change", sync);
  sync();
})();

// While « Redemander » is open, its reason is the comment: hide the ordinary comment box so the page asks once.
(function () {
  var reask = document.querySelector("details.reask");
  var box = document.querySelector("[data-hide-when-reask]");
  if (!reask || !box) return;
  function sync() { box.hidden = reask.open; }
  reask.addEventListener("toggle", sync);
  sync();
})();
