// État central de l'interface FCC+ et réactions aux événements du serveur.
import { agir, ecouter, lire, lireFichier } from "./api.js";

export const app = $state({
  connecte: false,
  vue: "taches", // « taches », « plugins » ou « reglages »
  panneau: true,
  theme: localStorage.getItem("fccplus-theme") || "systeme",
  projets: [],
  projet: "",
  modeles: [],
  modele: "",
  maxAgents: 3,
  quota: { requetes: 0, max: 0 },
  secretsMasques: 0,
  parAgent: {},
  historique: [],
  recherche: "",
  // Conversation affichée
  cle: null,
  titre: "",
  messages: [],
  brouillon: "",
  enCours: false,
  permissions: [],
  agents: [],
  pieces: [],
  erreur: null, // { message, action?: "reglages" }
  envoiEnCours: false,
  // Équipe d'agents et copies séparées (phase 4a)
  copies: [],
  info: null, // message de réussite passager
  confirmation: null, // { titre, texte, bouton, danger, action }
  diff: null, // { titre, texte }
});

let attenteCle = false;
let minuterieRoutage = null;

export async function demarrer() {
  ecouter(surEvenement, (ok) => (app.connecte = ok));
  await rafraichirEtat();
  await chargerHistorique();
  await chargerCopies();
  await rafraichirRoutage();
}

export async function rafraichirEtat() {
  const etat = await lire("/api/app/etat");
  if (etat.ok === false) return;
  app.projets = etat.projets || [];
  if (!app.projet) app.projet = etat.projet_courant || app.projets[0]?.chemin || "";
  app.modeles = etat.modeles || [];
  app.maxAgents = etat.max_agents || 3;
  app.quota = etat.quota || app.quota;
}

export function projetCourant() {
  return app.projets.find((p) => p.chemin === app.projet);
}

export async function chargerCopies() {
  if (!app.projet) { app.copies = []; return; }
  const liste = await lire(`/api/app/copies?projet=${encodeURIComponent(app.projet)}`);
  app.copies = Array.isArray(liste) ? liste : [];
}

export function confirmer(titre, texte, bouton, danger, action) {
  app.confirmation = { titre, texte, bouton, danger, action };
}

export async function voirCopie(copie) {
  const r = await lire(`/api/app/copies/diff?projet=${encodeURIComponent(app.projet)}&chemin=${encodeURIComponent(copie.chemin)}`);
  if (r.ok === false) { app.erreur = { message: r.message }; return; }
  app.diff = { titre: `Modifications de ${copie.nom}`, texte: r.diff || "(aucune modification)" };
}

export function fusionnerCopie(copie) {
  confirmer(
    "Fusionner ce travail dans le projet ?",
    `Les modifications de la copie « ${copie.nom} » (${copie.fichiers.length} fichier(s), +${copie.plus} −${copie.moins}) seront ajoutées à ton projet, puis la copie sera supprimée.`,
    "Fusionner", false,
    async () => {
      const r = await agir("/api/app/copies/fusionner", { projet: app.projet, chemin: copie.chemin });
      if (r.ok) app.info = r.message; else app.erreur = { message: r.message };
      await chargerCopies();
    },
  );
}

export function abandonnerCopie(copie) {
  confirmer(
    "Abandonner ce travail ?",
    `La copie « ${copie.nom} » et ses modifications seront supprimées définitivement. Ton projet ne change pas.`,
    "Abandonner", true,
    async () => {
      const r = await agir("/api/app/copies/abandonner", { projet: app.projet, chemin: copie.chemin });
      if (r.ok) app.info = r.message; else app.erreur = { message: r.message };
      await chargerCopies();
    },
  );
}

export function activerGit() {
  confirmer(
    "Activer Git dans ce projet ?",
    "Git garde l'historique de ton projet sur ce Mac (rien n'est envoyé sur Internet). Il permet à l'équipe d'agents de travailler dans des copies séparées que tu valides avant fusion. Un fichier .gitignore est ajouté pour ne jamais enregistrer tes fichiers secrets (.env, clés).",
    "Activer Git", false,
    async () => {
      const r = await agir("/api/app/projets/git", { projet: app.projet });
      if (r.ok) app.info = r.message; else app.erreur = { message: r.message };
      await rafraichirEtat();
    },
  );
}

export async function chargerHistorique() {
  if (!app.projet) return;
  const liste = await lire(`/api/app/historique?projet=${encodeURIComponent(app.projet)}`);
  app.historique = Array.isArray(liste) ? liste : [];
}

export async function rafraichirRoutage() {
  const r = await lire("/api/app/routage");
  if (r.ok === false) return;
  app.parAgent = r.par_agent || {};
  app.quota = r.quota || app.quota;
  app.secretsMasques = r.secrets_masques || 0;
}

function suivreRoutage(actif) {
  // Pas de boucle au repos : on ne relit le routage que pendant une tâche.
  if (actif && !minuterieRoutage) minuterieRoutage = setInterval(rafraichirRoutage, 4000);
  if (!actif && minuterieRoutage) { clearInterval(minuterieRoutage); minuterieRoutage = null; rafraichirRoutage(); }
}

export function nouvelleTache() {
  app.vue = "taches";
  app.cle = null;
  app.titre = "";
  app.messages = [];
  app.brouillon = "";
  app.permissions = [];
  app.agents = [];
  app.enCours = false;
  app.erreur = null;
  app.pieces = [];
}

export async function ouvrirConversation(item) {
  nouvelleTache();
  app.cle = item.cle;
  app.titre = item.titre;
  if (item.statut === "en_cours") { app.enCours = true; suivreRoutage(true); }
  const messages = await lire(`/api/app/conversation/${encodeURIComponent(item.session_id || item.cle)}?projet=${encodeURIComponent(item.projet || app.projet)}`);
  if (Array.isArray(messages)) app.messages = messages;
}

export async function choisirProjet(chemin) {
  app.projet = chemin;
  nouvelleTache();
  await chargerHistorique();
  await chargerCopies();
}

export async function ajouterProjet(chemin) {
  const r = await agir("/api/app/projets", { chemin });
  if (!r.ok) return r.message;
  await rafraichirEtat();
  await choisirProjet(r.chemin);
  return null;
}

export async function ajouterPieces(fichiers) {
  for (const fichier of fichiers) {
    if (fichier.size > 20 * 1024 * 1024) {
      app.erreur = { message: `« ${fichier.name} » est trop lourd (20 Mo au plus).` };
      continue;
    }
    app.pieces.push({ nom: fichier.name, type: fichier.type || "application/octet-stream", donnees_b64: await lireFichier(fichier) });
  }
}

export async function envoyer(texte) {
  if (!texte.trim() || app.envoiEnCours) return false;
  if (!app.projet) { app.erreur = { message: "Choisis d'abord un dossier de projet dans la barre de gauche." }; return false; }
  app.erreur = null;
  app.envoiEnCours = true;
  attenteCle = !app.cle;
  if (!app.titre) app.titre = texte.trim().split("\n")[0].slice(0, 80);
  const r = await agir("/api/app/envoyer", { projet: app.projet, texte, cle: app.cle, modele: app.modele, pieces: app.pieces });
  app.envoiEnCours = false;
  attenteCle = false;
  if (!r.ok) {
    app.erreur = { message: r.message, action: /clé|FCC ne démarre/i.test(r.message || "") ? "reglages" : undefined };
    return false;
  }
  app.cle = r.cle;
  app.pieces = [];
  return true;
}

export async function arreter() {
  if (app.cle) await agir(`/api/app/sessions/${encodeURIComponent(app.cle)}/arreter`);
}

export async function arreterTout() {
  await agir("/api/app/arreter-tout");
}

export async function arreterAgent(id) {
  if (app.cle) await agir(`/api/app/sessions/${encodeURIComponent(app.cle)}/agents/${encodeURIComponent(id)}/arreter`);
}

export async function repondre(permission, decision) {
  const r = await agir(`/api/app/sessions/${encodeURIComponent(permission.cle)}/permissions/${permission.id}`, { decision });
  if (!r.ok) app.erreur = { message: r.message };
}

export async function changerMaxAgents(n) {
  const r = await agir("/api/app/reglages/agents", { max: n });
  if (r.ok) app.maxAgents = n;
  else app.erreur = { message: r.message };
}

export function changerTheme(theme) {
  app.theme = theme;
  localStorage.setItem("fccplus-theme", theme);
}

// ------------------------------------------------------------------ événements

function estPourMoi(evenement) {
  if (evenement.cle && evenement.cle === app.cle) return true;
  return attenteCle && String(evenement.cle || "").startsWith("nouvelle-");
}

function surEvenement(e) {
  if (e.type === "bonjour") return;
  if (e.type === "session") {
    if (!estPourMoi(e)) { if (e.statut !== "en_cours") chargerHistorique(); return; }
    app.cle = e.cle;
    app.titre = e.titre || app.titre;
    app.enCours = e.statut === "en_cours";
    suivreRoutage(app.enCours);
    if (!app.enCours) { app.brouillon = ""; app.permissions = []; chargerHistorique(); chargerCopies(); }
    return;
  }
  if (!estPourMoi(e)) return;
  switch (e.type) {
    case "texte":
      app.brouillon += e.delta;
      break;
    case "message":
      if (e.sous_agent) break; // le détail des sous-agents reste dans le panneau de droite
      if (e.role === "assistant") app.brouillon = "";
      app.messages.push({ role: e.role, blocs: e.blocs });
      break;
    case "permission":
      app.permissions.push(e);
      break;
    case "permission_reglee":
      app.permissions = app.permissions.filter((p) => p.id !== e.id);
      break;
    case "agents":
      app.agents = e.agents;
      break;
    case "fin":
      if (!e.ok) app.erreur = { message: e.message || "Claude Code a rencontré une erreur." };
      break;
    case "erreur":
      app.erreur = { message: e.message, action: /clé|401|authent/i.test(e.message || "") ? "reglages" : undefined };
      break;
  }
}
