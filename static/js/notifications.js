// Bouton « Recevoir les notifications sur cet appareil » (page Mes réglages).
(function () {
  var zone = document.getElementById('notif-appareil');
  if (!zone) return;
  var cle = zone.dataset.cle, etat = document.getElementById('notif-etat'),
      bouton = document.getElementById('notif-activer'), guide = document.getElementById('notif-iphone');
  function dire(t) { etat.textContent = t; }
  function versOctets(b64) {
    var p = '='.repeat((4 - b64.length % 4) % 4), s = atob((b64 + p).replace(/-/g, '+').replace(/_/g, '/'));
    return Uint8Array.from(s, function (c) { return c.charCodeAt(0); });
  }
  var iphone = /iPhone|iPad|iPod/.test(navigator.userAgent);
  var installee = window.matchMedia('(display-mode: standalone)').matches || navigator.standalone;
  if (!('serviceWorker' in navigator) || !('PushManager' in window)) {
    if (iphone && !installee) { guide.hidden = false; dire("Sur iPhone, ajoutez d'abord l'appli à l'écran d'accueil."); }
    else dire("Cet appareil ne sait pas recevoir de notifications. Vous serez prévenu par email.");
    bouton.hidden = true;
    return;
  }
  navigator.serviceWorker.ready.then(function (reg) {
    return reg.pushManager.getSubscription();
  }).then(function (abo) {
    if (abo && Notification.permission === 'granted') { dire('Les notifications sont activées sur cet appareil.'); bouton.textContent = 'Réactiver les notifications'; }
  });
  bouton.addEventListener('click', function () {
    bouton.disabled = true;
    Notification.requestPermission().then(function (p) {
      if (p !== 'granted') throw new Error('refus');
      return navigator.serviceWorker.ready;
    }).then(function (reg) {
      return reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: versOctets(cle) });
    }).then(function (abo) {
      return fetch(zone.dataset.url, { method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': zone.dataset.csrf }, body: JSON.stringify(abo) });
    }).then(function (r) {
      if (!r.ok) throw new Error('serveur');
      dire('C’est fait : vous recevrez les notifications sur cet appareil.');
    }).catch(function (e) {
      dire(e.message === 'refus'
        ? "Les notifications ont été refusées. Vous pouvez les autoriser dans les réglages du téléphone."
        : "Ça n'a pas marché. Réessayez plus tard ; en attendant, vous êtes prévenu par email.");
    }).finally(function () { bouton.disabled = false; });
  });
})();
