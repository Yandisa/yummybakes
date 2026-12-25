/* App install pop-up and service worker registration */
(function () {
  if ('serviceWorker' in navigator) {
    window.addEventListener('load', () => navigator.serviceWorker.register('/sw.js').catch(() => {}));
  }

  const popup = document.getElementById('installPopup');
  if (!popup) return;

  const SNOOZE_KEY = 'yb-install-snoozed-until';
  const SNOOZE_DAYS = 14;
  const SHOW_AFTER_MS = 3000;
  const installButtons = document.querySelectorAll('[data-install]');
  const confirmBtn = document.getElementById('installConfirm');
  const iosSteps = document.getElementById('installIos');
  const intro = document.getElementById('installIntro');
  let installEvent = null;

  // Storage can be blocked in private browsing
  const read = () => { try { return Number(localStorage.getItem(SNOOZE_KEY)) || 0; } catch (e) { return 0; } };
  const write = v => { try { localStorage.setItem(SNOOZE_KEY, v); } catch (e) {} };

  const isInstalled = window.matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
  // iPadOS reports itself as a Mac, so touch support tells them apart
  const isIos = /iphone|ipad|ipod/i.test(navigator.userAgent) ||
    (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  if (isInstalled) return;

  const open = () => { popup.hidden = false; };
  const close = () => { popup.hidden = true; };
  const snooze = () => { write(Date.now() + SNOOZE_DAYS * 864e5); close(); };
  const offer = () => {
    installButtons.forEach(b => { b.hidden = false; });
    // Don't interrupt someone filling in an order or message
    if (popup.dataset.auto === 'true' && Date.now() > read()) setTimeout(() => { if (isIos || installEvent) open(); }, SHOW_AFTER_MS);
  };

  window.addEventListener('beforeinstallprompt', event => {
    event.preventDefault();
    installEvent = event;
    offer();
  });

  if (isIos) {
    // iPhones have no install button for websites, so show the steps instead
    iosSteps.hidden = false;
    intro.hidden = true;
    confirmBtn.hidden = true;
    offer();
  }

  confirmBtn.addEventListener('click', async () => {
    if (!installEvent) return close();
    const event = installEvent;
    installEvent = null;
    close();
    event.prompt();
    const choice = await event.userChoice;
    if (choice.outcome !== 'accepted') snooze();
  });

  installButtons.forEach(b => b.addEventListener('click', open));
  popup.querySelectorAll('[data-install-close]').forEach(b => b.addEventListener('click', snooze));
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && !popup.hidden) snooze(); });
  window.addEventListener('appinstalled', () => {
    close();
    installButtons.forEach(b => { b.hidden = true; });
  });
})();
