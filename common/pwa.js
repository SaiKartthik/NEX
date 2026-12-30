'use strict';
// Register offline support and expose the browser install prompt.
let installPrompt;
const installButton = document.getElementById('install-app');
if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => navigator.serviceWorker.register('/service-worker.js', {
    updateViaCache: 'none'
  }).catch(() => {}));
}
window.addEventListener('beforeinstallprompt', event => {
  event.preventDefault();
  installPrompt = event;
  installButton.hidden = false;
});
installButton.addEventListener('click', async () => {
  if (!installPrompt) return;
  installPrompt.prompt();
  await installPrompt.userChoice;
  installPrompt = null;
  installButton.hidden = true;
});
window.addEventListener('appinstalled', () => { installPrompt = null; installButton.hidden = true; });
