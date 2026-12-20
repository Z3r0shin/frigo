// Shows each push as a notification (title only) and opens the board on tap. One per note: a newer push about the
// same note replaces the one still shown, and still rings.
self.addEventListener("push", function (event) {
  var data = {};
  try { data = event.data ? event.data.json() : {}; } catch (e) {}
  event.waitUntil(self.registration.showNotification(data.title || "Babillard familial", {
    body: "",
    icon: "/static/board/icons/icon-192.png",
    tag: data.url || "/",
    renotify: true,
    data: { url: data.url || "/" }
  }));
});

self.addEventListener("notificationclick", function (event) {
  event.notification.close();
  var target = new URL((event.notification.data && event.notification.data.url) || "/", self.location.origin).href;
  event.waitUntil(clients.matchAll({ type: "window", includeUncontrolled: true }).then(function (list) {
    for (var i = 0; i < list.length; i++) {
      if ("focus" in list[i]) {
        return list[i].focus()
          .then(function (c) { return "navigate" in c ? c.navigate(target) : c; })
          .catch(function () { return clients.openWindow(target); });
      }
    }
    return clients.openWindow(target);
  }));
});
