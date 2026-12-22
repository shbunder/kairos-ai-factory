// The page's worker. It shows a notice when the hub sends one (push.py), and nothing else: no fetch is handled
// here, so the page is always fetched from the hub and nothing is cached.

self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (event) => event.waitUntil(self.clients.claim()));

// Every message shows a notice: a browser that gets a message without one stops sending.
self.addEventListener('push', (event) => {
  const news = event.data ? event.data.json() : {};
  event.waitUntil(self.registration.showNotification(news.title || 'Kairos', {
    body: news.body || '',
    tag: news.tag || 'kairos',
    data: { url: news.url || '/' },
  }));
});

// A tap opens the page of the project, in the window that is open, or a new one.
self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const url = new URL(event.notification.data.url, self.location.origin).href;
  event.waitUntil((async () => {
    const open = (await self.clients.matchAll({ type: 'window', includeUncontrolled: true }))[0];
    if (!open) return self.clients.openWindow(url);
    await open.focus();
    return open.navigate(url);
  })());
});
