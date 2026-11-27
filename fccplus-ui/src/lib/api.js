// Échanges avec le serveur FCC+ (même machine uniquement).
// Chaque action porte l'en-tête X-FCCPlus, exigé par le serveur.

export async function lire(chemin) {
  const reponse = await fetch(chemin);
  const donnees = await reponse.json().catch(() => ({ ok: false, message: "Réponse illisible du serveur FCC+." }));
  if (!reponse.ok && donnees.ok === undefined) donnees.ok = false;
  return donnees;
}

export async function agir(chemin, corps = {}) {
  const reponse = await fetch(chemin, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-FCCPlus": "1" },
    body: JSON.stringify(corps),
  });
  const donnees = await reponse.json().catch(() => ({ ok: false, message: "Réponse illisible du serveur FCC+." }));
  if (!reponse.ok && donnees.ok === undefined) donnees.ok = false;
  return donnees;
}

// Connexion en direct : se reconnecte toute seule si fccplus redémarre.
export function ecouter(surEvenement, surEtat) {
  let socket = null;
  let attente = 1000;
  let arrete = false;
  function ouvrir() {
    const protocole = location.protocol === "https:" ? "wss" : "ws";
    socket = new WebSocket(`${protocole}://${location.host}/api/app/flux`);
    socket.onopen = () => { attente = 1000; surEtat(true); };
    socket.onmessage = (e) => { try { surEvenement(JSON.parse(e.data)); } catch { /* ignoré */ } };
    socket.onclose = () => {
      surEtat(false);
      if (!arrete) setTimeout(ouvrir, attente);
      attente = Math.min(attente * 2, 15000);
    };
  }
  ouvrir();
  return () => { arrete = true; socket?.close(); };
}

export function lireFichier(fichier) {
  return new Promise((resoudre, rejeter) => {
    const lecteur = new FileReader();
    lecteur.onload = () => resoudre(String(lecteur.result).split(",", 2)[1] || "");
    lecteur.onerror = () => rejeter(new Error(`Impossible de lire ${fichier.name}`));
    lecteur.readAsDataURL(fichier);
  });
}
