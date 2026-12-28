// The page's worker. It shows a notice when the hub sends one (push.py), and nothing else: no fetch is handled
// here, so the page is always fetched from the hub and nothing is cached.

self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (event) => event.waitUntil(self.clients.claim()));

// Every message shows a notice: a browser that gets a message without one stops sending. A browser that knows
// declarative push shows the message and opens its address by itself. Where it asks this script too, `navigate`
// keeps it so: on an iPhone the tap below is not heard while the app is still open in the background.
self.addEventListener('push', (event) => {
  const news = (event.data && event.data.json().notification) || {};
  const url = new URL(news.navigate || '/', self.location.origin).href;
  event.waitUntil(self.registration.showNotification(news.title || 'Kairos', {
    body: news.body || '',
    tag: news.tag || 'kairos',
    navigate: url,
    data: { url },
  }));
});

// A tap opens the question, in the window that is open, or a new one.
self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const { url } = event.notification.data;
  event.waitUntil((async () => {
    const open = (await self.clients.matchAll({ type: 'window', includeUncontrolled: true }))[0];
    if (!open) return self.clients.openWindow(url);
    await open.focus();
    return open.navigate(url);
  })());
});
