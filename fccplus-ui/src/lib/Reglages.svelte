<script>
  import { onMount } from "svelte";
  import { agir, lire } from "./api.js";
  import { app, changerTheme, confirmer, rafraichirEtat } from "./etat.svelte.js";

  let section = $state("cles");
  let donnees = $state(null);
  let messages = $state({}); // par fournisseur : { ok, message }
  let saisies = $state({}); // clé tapée par fournisseur
  let ouvertes = $state({}); // champ de clé visible
  let ajoutModele = $state({});
  let erreur = $state("");

  const sections = [
    ["cles", "Fournisseurs et clés"], ["modeles", "Modèles par rôle"], ["agents", "Agents"],
    ["video", "Vidéo"], ["secrets", "Filtre anti-secrets"], ["apparence", "Apparence"],
  ];

  let equipe = $state(null);

  async function chargerEquipe() {
    const r = await lire("/api/app/equipe");
    if (r.ok !== false) equipe = r;
  }
  async function basculerEquipe(active) {
    const r = await agir("/api/app/equipe", { active });
    if (!r.ok) erreur = r.message;
    await chargerEquipe();
  }
  async function copierEquipe() {
    const r = await agir("/api/app/equipe/copier", { projet: app.projet });
    if (r.ok) app.info = r.message; else erreur = r.message;
  }

  let video = $state(null);
  let videoTest = $state(null); // { ok, message }
  let cookiesSaisie = $state("");
  let cookiesOuvert = $state(false);

  async function chargerVideo() {
    const r = await lire("/api/app/video");
    if (r.ok !== false) video = r;
  }
  async function reglerVideo(corps) {
    erreur = "";
    const r = await agir("/api/app/video", corps);
    if (r.ok === false) erreur = r.message;
    else video = r;
  }
  function choisirMoteur(moteur) {
    if (moteur !== "gemini") return reglerVideo({ moteur });
    confirmer(
      "Laisser Gemini regarder les vidéos ?",
      "Chaque vidéo analysée sera envoyée à Google (YouTube : le lien ; autre vidéo : le fichier, supprimé après la réponse). Gemini la regarde en entier, image et son. N'analyse pas de vidéo privée avec ce moteur.",
      "Activer Gemini",
      false,
      () => reglerVideo({ moteur }),
    );
  }
  function activerCookies() {
    const chemin = cookiesSaisie.trim();
    if (!chemin) return;
    confirmer(
      "Utiliser ce fichier de cookies ?",
      "Il permet de lire des vidéos Instagram ou Facebook réservées aux comptes connectés. N'utilise que les cookies d'un compte secondaire, jamais ceux de ton compte principal : le fichier donne accès au compte.",
      "Activer",
      true,
      async () => { await reglerVideo({ cookies: chemin }); if (!erreur) { cookiesOuvert = false; cookiesSaisie = ""; } },
    );
  }
  async function testerVideo() {
    videoTest = { ok: false, message: "Lecture d'une courte vidéo de test…" };
    videoTest = await agir("/api/app/video/verifier", {});
    await chargerVideo();
  }

  async function charger() {
    const r = await lire("/api/app/reglages");
    if (r.ok === false) erreur = r.message || "Réglages indisponibles.";
    else donnees = r;
  }
  onMount(() => { charger(); chargerEquipe(); chargerVideo(); });

  async function tester(f) {
    messages[f.id] = { ok: false, message: "Vérification en cours…" };
    const r = await agir(`/api/app/reglages/cles/${f.id}`, saisies[f.id] ? { cle: saisies[f.id] } : {});
    messages[f.id] = r;
    if (r.ok) { saisies[f.id] = ""; ouvertes[f.id] = false; }
    await charger();
  }

  async function action(chemin, corps) {
    erreur = "";
    const r = await agir(chemin, corps);
    if (!r.ok) erreur = r.message;
    await charger();
    await rafraichirEtat();
  }

  function deplacer(role, index, sens) {
    const liste = role.modeles.map((m) => m.ref);
    const cible = index + sens;
    if (cible < 0 || cible >= liste.length) return;
    [liste[index], liste[cible]] = [liste[cible], liste[index]];
    action(`/api/app/reglages/roles/${role.id}`, { modeles: liste });
  }
  function retirer(role, index) {
    const liste = role.modeles.map((m) => m.ref).filter((_, i) => i !== index);
    action(`/api/app/reglages/roles/${role.id}`, { modeles: liste });
  }
  function ajouter(role) {
    const ref = (ajoutModele[role.id] || "").trim();
    if (!ref) return;
    ajoutModele[role.id] = "";
    action(`/api/app/reglages/roles/${role.id}`, { modeles: [...role.modeles.map((m) => m.ref), ref] });
  }
</script>

<div class="reglages">
  <nav aria-label="Sections des réglages">
    <button type="button" class="retour" onclick={() => (app.vue = "taches")}>← Retour aux tâches</button>
    {#each sections as [id, label] (id)}
      <button type="button" class:actif={section === id} onclick={() => (section = id)}>{label}</button>
    {/each}
  </nav>

  <main>
    {#if erreur}<p class="erreur" role="alert">{erreur}</p>{/if}
    {#if !donnees}
      <p class="info">Chargement des réglages…</p>
    {:else if section === "cles"}
      <h1>Fournisseurs et clés</h1>
      <p class="info">Tes clés sont rangées dans le Trousseau de ton Mac, jamais dans un fichier. Seules les offres gratuites sont proposées.</p>
      <ul class="liste">
        {#each donnees.fournisseurs as f (f.id)}
          <li>
            <span class="point" style="background:{f.ok ? 'var(--vert)' : '#9C9A93'}"></span>
            <span class="texte"><b>{f.nom}</b><small>{f.detail}</small>
              {#if messages[f.id]}<small class={messages[f.id].ok ? "ok" : "ko"}>{messages[f.id].message}</small>{/if}
            </span>
            {#if ouvertes[f.id]}
              <label class="sr" for="cle-{f.id}">Clé {f.nom}</label>
              <input id="cle-{f.id}" type="password" autocomplete="off" placeholder="Colle la clé" bind:value={saisies[f.id]} />
              <button type="button" class="btn bleu" onclick={() => tester(f)}>Vérifier</button>
            {:else}
              {#if f.ok}<button type="button" class="btn" onclick={() => tester(f)}>Tester</button>{/if}
              {#if f.id !== "freellmapi"}<button type="button" class="btn" onclick={() => (ouvertes[f.id] = true)}>{f.ok ? "Changer" : "Ajouter une clé"}</button>{/if}
            {/if}
          </li>
        {/each}
      </ul>
    {:else if section === "modeles"}
      <h1>Modèles par rôle</h1>
      <p class="info">FCC+ choisit le modèle selon la tâche. Le premier de chaque liste est utilisé ; les suivants prennent le relais en cas de saturation.</p>
      <div class="profils" role="radiogroup" aria-label="Profil">
        {#each donnees.profils as p (p.id)}
          <button type="button" role="radio" aria-checked={donnees.profil === p.id} class:choisi={donnees.profil === p.id} onclick={() => action("/api/app/reglages/profil", { profil: p.id })}>
            <b>{p.label}</b><span>{p.description}</span>
          </button>
        {/each}
      </div>
      {#each donnees.roles as r (r.id)}
        <section class="role">
          <h2>{r.nom} <small>{r.quand}</small></h2>
          <ol>
            {#each r.modeles as m, i (m.ref)}
              <li class:premier={i === 0}>
                <span title={m.ref}>{i + 1}. {m.label}</span>
                <button type="button" aria-label="Monter {m.label}" disabled={i === 0} onclick={() => deplacer(r, i, -1)}>↑</button>
                <button type="button" aria-label="Descendre {m.label}" disabled={i === r.modeles.length - 1} onclick={() => deplacer(r, i, 1)}>↓</button>
                <button type="button" aria-label="Retirer {m.label}" disabled={r.modeles.length === 1} onclick={() => retirer(r, i)}>×</button>
              </li>
            {/each}
          </ol>
          <form onsubmit={(e) => { e.preventDefault(); ajouter(r); }}>
            <label class="sr" for="ajout-{r.id}">Ajouter un modèle au rôle {r.nom}</label>
            <input id="ajout-{r.id}" type="text" placeholder="fournisseur/modèle, ex. nvidia_nim/…" bind:value={ajoutModele[r.id]} />
            <button type="submit" class="btn">Ajouter</button>
          </form>
        </section>
      {/each}
    {:else if section === "agents"}
      <h1>Agents</h1>
      <p class="info">Dans une tâche lancée depuis FCC+, le chef de projet comprend ta demande et la répartit entre l'équipe. Le codeur travaille dans une copie séparée de ton projet : tu valides la fusion en un clic (panneau de droite).</p>
      {#if equipe}
        <label class="interrupteur">
          <input type="checkbox" checked={equipe.active} onchange={(e) => basculerEquipe(e.currentTarget.checked)} />
          <span>Équipe d'agents FCC+ {equipe.active ? "activée" : "désactivée"}</span>
        </label>
        <ul class="liste equipe">
          {#each equipe.agents as a (a.id)}
            <li>
              <span class="texte"><b>{a.nom}</b><small>{a.role}</small></span>
              <span class="modele">{a.modele}{a.copie_separee === "oui" ? " · copie séparée" : ""}</span>
            </li>
          {/each}
        </ul>
      {/if}
      <label class="champ">Requêtes simultanées
        <select value={donnees.max_agents} onchange={(e) => action("/api/app/reglages/agents", { max: Number(e.currentTarget.value) })}>
          {#each [1, 2, 3, 4, 5, 6] as n (n)}<option value={n}>{n}</option>{/each}
        </select>
      </label>
      <p class="info">2 à 3 évitent de dépasser le quota NVIDIA. Ce réglage limite aussi le nombre d'agents qui travaillent en même temps.</p>
      <button type="button" class="btn" onclick={copierEquipe} disabled={!app.projet}>Copier l'équipe dans ce projet</button>
      <p class="info petit">Pour utiliser les mêmes agents avec <code>fcc-claude</code> dans un terminal : les fichiers vont dans <code>.claude/agents/</code> du projet.</p>
    {:else if section === "video"}
      <h1>Vidéo</h1>
      <p class="info">Donne un lien (YouTube, TikTok, Instagram, X…) ou un fichier vidéo dans une tâche : le plugin Watch en extrait des images et la parole. Les images sont lues par le modèle « vision ».</p>
      {#if !video}
        <p class="info">Chargement…</p>
      {:else}
        <ul class="liste">
          {#each video.etat as l (l.nom)}
            <li>
              <span class="point" style="background:{l.ok ? 'var(--vert)' : 'var(--orange)'}"></span>
              <span class="texte"><b>{l.nom}</b><small>{l.detail}</small></span>
            </li>
          {/each}
          <li>
            <span class="texte"><b>Test réel</b><small>Lit une vidéo publique de 19 secondes.</small>
              {#if videoTest}<small class={videoTest.ok ? "ok" : "ko"}>{videoTest.message}</small>{/if}
            </span>
            <button type="button" class="btn" onclick={testerVideo}>Tester</button>
          </li>
        </ul>

        <h2 class="titre">Niveau de détail</h2>
        <div class="profils" role="radiogroup" aria-label="Niveau de détail">
          {#each video.niveaux as n (n.id)}
            <button type="button" role="radio" aria-checked={video.reglages.niveau === n.id} class:choisi={video.reglages.niveau === n.id} onclick={() => reglerVideo({ niveau: n.id })}>
              <b>{n.label}</b><span>{n.description}</span>
            </button>
          {/each}
        </div>

        <h2 class="titre">Vidéos sans sous-titres</h2>
        <div class="profils" role="radiogroup" aria-label="Transcription">
          <button type="button" role="radio" aria-checked={video.reglages.transcription === "groq"} class:choisi={video.reglages.transcription === "groq"} onclick={() => reglerVideo({ transcription: "groq" })}>
            <b>Transcrire avec Groq</b><span>{video.cles.groq ? "Le son est envoyé à Groq (gratuit), puis la parole revient en texte." : "Ajoute d'abord ta clé Groq dans « Fournisseurs et clés »."}</span>
          </button>
          <button type="button" role="radio" aria-checked={video.reglages.transcription === "aucune"} class:choisi={video.reglages.transcription === "aucune"} onclick={() => reglerVideo({ transcription: "aucune" })}>
            <b>Ne rien envoyer</b><span>Sans sous-titres, seules les images sont analysées.</span>
          </button>
        </div>
        <p class="info petit">La transcription sur ce Mac (WhisperX) est désactivée : elle demande 1,5 Go et serait très lente ici.</p>

        <h2 class="titre">Moteur</h2>
        <div class="profils" role="radiogroup" aria-label="Moteur">
          <button type="button" role="radio" aria-checked={video.reglages.moteur === "local"} class:choisi={video.reglages.moteur === "local"} onclick={() => choisirMoteur("local")}>
            <b>Images + texte (recommandé)</b><span>La vidéo est découpée sur ce Mac ; seules les images choisies partent au modèle vision.</span>
          </button>
          <button type="button" role="radio" aria-checked={video.reglages.moteur === "gemini"} class:choisi={video.reglages.moteur === "gemini"} onclick={() => choisirMoteur("gemini")}>
            <b>Gemini (Google)</b><span>{video.cles.gemini ? "Gemini regarde la vidéo entière, image et son. La vidéo est envoyée à Google." : "Ajoute d'abord ta clé Gemini dans « Fournisseurs et clés »."}</span>
          </button>
        </div>

        <h2 class="titre">Cookies (Instagram, Facebook)</h2>
        {#if video.reglages.cookies}
          <p class="info">Activés : <code>{video.reglages.cookies}</code></p>
          <button type="button" class="btn" onclick={() => reglerVideo({ cookies: "" })}>Désactiver les cookies</button>
        {:else if cookiesOuvert}
          <p class="info">Exporte les cookies d'un <b>compte secondaire</b> au format « cookies.txt », puis indique le chemin complet du fichier.</p>
          <form class="ligne-form" onsubmit={(e) => { e.preventDefault(); activerCookies(); }}>
            <label class="sr" for="cookies-chemin">Chemin du fichier de cookies</label>
            <input id="cookies-chemin" type="text" placeholder="/Users/…/cookies.txt" bind:value={cookiesSaisie} />
            <button type="submit" class="btn bleu">Activer</button>
            <button type="button" class="btn" onclick={() => (cookiesOuvert = false)}>Annuler</button>
          </form>
        {:else}
          <p class="info">Désactivés. Certaines vidéos Instagram ou Facebook ne se lisent qu'avec un compte connecté. Les cookies de ton navigateur ne sont jamais utilisés.</p>
          <button type="button" class="btn" onclick={() => (cookiesOuvert = true)}>Utiliser un fichier de cookies…</button>
        {/if}
      {/if}
    {:else if section === "secrets"}
      <h1>Filtre anti-secrets</h1>
      <p class="info">Avant chaque envoi, FCC+ cherche les clés, jetons et mots de passe dans la conversation.</p>
      <div class="profils" role="radiogroup" aria-label="Mode du filtre">
        <button type="button" role="radio" aria-checked={donnees.anti_secrets === "masquer"} class:choisi={donnees.anti_secrets === "masquer"} onclick={() => action("/api/app/reglages/anti-secrets", { mode: "masquer" })}>
          <b>Masquer</b><span>Le secret est remplacé par un repère ; la tâche continue.</span>
        </button>
        <button type="button" role="radio" aria-checked={donnees.anti_secrets === "bloquer"} class:choisi={donnees.anti_secrets === "bloquer"} onclick={() => action("/api/app/reglages/anti-secrets", { mode: "bloquer" })}>
          <b>Bloquer</b><span>Rien n'est envoyé tant que le secret est dans la conversation.</span>
        </button>
      </div>
    {:else}
      <h1>Apparence</h1>
      <div class="profils" role="radiogroup" aria-label="Thème">
        {#each [["clair", "Clair"], ["sombre", "Sombre"], ["systeme", "Comme le Mac"]] as [id, label] (id)}
          <button type="button" role="radio" aria-checked={app.theme === id} class:choisi={app.theme === id} onclick={() => changerTheme(id)}><b>{label}</b></button>
        {/each}
      </div>
    {/if}
  </main>
</div>

<style>
  .reglages { flex-grow: 1; display: flex; min-width: 0; }
  nav { width: 240px; flex-shrink: 0; border-right: 1px solid var(--bord); padding: 16px 12px; display: flex; flex-direction: column; gap: 4px; }
  nav button { height: 38px; border-radius: 8px; border: none; background: transparent; text-align: left; padding: 0 12px; font-size: 14px; }
  nav .actif { background: var(--actif); font-weight: 600; }
  .retour { color: var(--texte2); margin-bottom: 10px; }
  main { flex-grow: 1; overflow-y: auto; padding: 32px 48px; max-width: 900px; }
  h1 { margin: 0 0 6px; font-size: 24px; }
  .info { margin: 0 0 18px; font-size: 14px; color: var(--texte2); }
  .erreur { color: var(--rouge); }
  .liste { list-style: none; margin: 0; padding: 0; border: 1px solid var(--bord); border-radius: 12px; overflow: hidden; }
  .liste li { display: flex; align-items: center; gap: 12px; padding: 12px 16px; border-bottom: 1px solid var(--bord); flex-wrap: wrap; }
  .liste li:last-child { border-bottom: none; }
  .point { width: 10px; height: 10px; border-radius: 50%; flex-shrink: 0; }
  .texte { display: flex; flex-direction: column; gap: 2px; flex-grow: 1; min-width: 200px; }
  .texte small { font-size: 13px; color: var(--texte2); } .texte .ok { color: var(--vert); } .texte .ko { color: var(--rouge); }
  .liste input { height: 36px; border: 1px solid var(--bord2); border-radius: 8px; padding: 0 10px; background: var(--fond); min-width: 240px; }
  .profils { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 12px; margin-bottom: 20px; }
  .profils button { min-height: 72px; border-radius: 12px; padding: 14px; text-align: left; display: flex; flex-direction: column; gap: 6px; background: var(--fond); border: 1.5px solid var(--bord); }
  .profils button span { font-size: 13px; color: var(--texte2); line-height: 1.45; }
  .profils .choisi { border-color: var(--bleu); background: var(--actif); }
  .role { border: 1px solid var(--bord); border-radius: 12px; padding: 14px 16px; margin-bottom: 12px; }
  .role h2 { margin: 0 0 8px; font-size: 15px; } .role h2 small { font-weight: 400; color: var(--texte2); font-size: 13px; margin-left: 6px; }
  .role ol { list-style: none; margin: 0 0 10px; padding: 0; display: flex; flex-direction: column; gap: 6px; }
  .role li { display: flex; align-items: center; gap: 6px; font-size: 13.5px; }
  .role li span { flex-grow: 1; } .role .premier span { font-weight: 600; }
  .role li button { width: 30px; height: 30px; border-radius: 6px; border: 1px solid var(--bord); background: transparent; }
  .role form { display: flex; gap: 8px; }
  .role input { flex-grow: 1; height: 34px; border: 1px dashed var(--bord2); border-radius: 8px; padding: 0 10px; background: var(--fond); font-size: 13px; }
  .interrupteur { display: flex; gap: 10px; align-items: center; font-size: 15px; font-weight: 600; margin-bottom: 14px; }
  .interrupteur input { width: 20px; height: 20px; }
  .equipe { margin-bottom: 18px; }
  .modele { font-size: 13px; color: var(--texte2); }
  .petit { font-size: 13px; margin-top: 8px; }
  .champ { display: flex; gap: 12px; align-items: center; font-size: 14px; margin-bottom: 16px; }
  .titre { font-size: 16px; margin: 24px 0 10px; }
  .ligne-form { display: flex; gap: 8px; flex-wrap: wrap; }
  .ligne-form input { flex-grow: 1; min-width: 260px; height: 36px; border: 1px solid var(--bord2); border-radius: 8px; padding: 0 10px; background: var(--fond); }
  .champ select { height: 36px; border-radius: 8px; border: 1px solid var(--bord2); background: var(--fond); padding: 0 8px; }
</style>
