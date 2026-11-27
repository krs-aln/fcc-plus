<script>
  // Onglet Plugins : installés (par projet), catalogue des marketplaces, marketplaces.
  import { agir, lire } from "./api.js";
  import { app, projetCourant, confirmer } from "./etat.svelte.js";

  let section = $state("installes");
  let installes = $state(null);
  let catalogue = $state(null);
  let marketplaces = $state([]);
  let recherche = $state("");
  let filtre = $state("");
  let erreur = $state("");
  let chargement = $state(false);
  let actualisation = $state(false);
  let details = $state({}); // par id : { chargement, donnees, message }
  let aInstaller = $state(null); // plugin dont la fenêtre d'installation est ouverte
  let partout = $state(false);
  let installation = $state(false);
  let source = $state("");
  let minuterie = null;

  const sections = [["installes", "Installés"], ["catalogue", "Catalogue"], ["marketplaces", "Marketplaces"]];
  const nomProjet = $derived(projetCourant()?.nom || "aucun projet");
  const mesPlugins = $derived((installes || []).filter((p) => !p.gere));
  const geres = $derived((installes || []).filter((p) => p.gere));
  const parId = $derived(Object.fromEntries((installes || []).map((p) => [p.id, p])));

  async function chargerInstalles() {
    const r = await lire(`/api/app/plugins/installes?projet=${encodeURIComponent(app.projet)}`);
    if (r.ok === false) { erreur = r.message; return; }
    installes = r.plugins;
  }
  async function chercher() {
    chargement = true;
    const r = await lire(`/api/app/plugins/catalogue?q=${encodeURIComponent(recherche)}&marketplace=${encodeURIComponent(filtre)}`);
    chargement = false;
    if (r.ok === false) { erreur = r.message; return; }
    catalogue = r;
  }
  async function chargerMarketplaces() {
    const r = await lire("/api/app/plugins/marketplaces");
    if (r.ok !== false) marketplaces = r.marketplaces;
  }
  function surSaisie() {
    clearTimeout(minuterie);
    minuterie = setTimeout(chercher, 250);
  }
  function choisirFiltre(nom) { filtre = filtre === nom ? "" : nom; chercher(); }

  // Changer de projet dans la barre de gauche recharge l'état par projet.
  $effect(() => { app.projet; installes = null; details = {}; chargerInstalles(); });
  $effect(() => {
    if (section === "catalogue" && !catalogue) chercher();
    if (section === "marketplaces" && !marketplaces.length) chargerMarketplaces();
  });

  async function apres(r) {
    if (r.ok) { app.info = r.message; erreur = ""; } else erreur = r.message;
    await chargerInstalles();
  }

  async function installer() {
    installation = true;
    const r = await agir("/api/app/plugins/installer", { id: aInstaller.id, projet: app.projet, partout });
    installation = false;
    aInstaller = null;
    await apres(r);
  }
  async function basculer(p, actif) {
    await apres(await agir("/api/app/plugins/activer", { id: p.id, projet: app.projet, actif }));
  }
  function desinstaller(p) {
    const tous = p.portee === "user";
    confirmer(
      `Désinstaller « ${p.nom} » ?`,
      tous
        ? "Ce plugin est installé pour tous tes projets : il sera retiré partout. Pour le couper seulement ici, décoche plutôt « Actif dans ce projet »."
        : `Le plugin sera retiré du projet « ${nomProjet} ». Les autres projets ne changent pas.`,
      "Désinstaller", true,
      async () => apres(await agir("/api/app/plugins/desinstaller", { id: p.id, projet: app.projet })),
    );
  }
  async function voirDetails(p) {
    if (details[p.id]?.donnees) { delete details[p.id]; return; }
    details[p.id] = { chargement: true };
    const r = await lire(`/api/app/plugins/details?id=${encodeURIComponent(p.id)}&projet=${encodeURIComponent(app.projet)}`);
    details[p.id] = r.ok ? { donnees: r.details } : { message: r.message };
  }
  function resume(d) {
    const parties = [
      [d.competences, "compétence"], [d.agents, "agent"], [d.commandes, "commande"],
      [d.automatismes, "automatisme"], [d.serveurs_mcp, "serveur MCP"], [d.serveurs_lsp, "serveur de langage"],
    ].filter(([n]) => n > 0).map(([n, nom]) => `${n} ${nom}${n > 1 ? "s" : ""}`);
    return parties.length ? parties.join(", ") : "aucun élément déclaré";
  }

  async function actualiser() {
    actualisation = true;
    const r = await agir("/api/app/plugins/actualiser");
    actualisation = false;
    if (r.ok) { app.info = r.message; catalogue = null; if (section === "catalogue") chercher(); } else erreur = r.message;
  }
  function ajouterMarketplace() {
    const valeur = source.trim();
    if (!valeur) return;
    confirmer(
      "Ajouter cette marketplace ?",
      valeur === "anthropics/claude-plugins-official"
        ? "Les plugins officiels, listés par Anthropic, apparaîtront dans le catalogue."
        : `Les plugins de « ${valeur} » apparaîtront dans le catalogue. Une marketplace communautaire n'est pas vérifiée par Anthropic : n'ajoute que celles dont tu connais l'auteur.`,
      "Ajouter", false,
      async () => {
        const r = await agir("/api/app/plugins/marketplaces/ajouter", { source: valeur });
        if (r.ok) { app.info = r.message; source = ""; catalogue = null; } else erreur = r.message;
        await chargerMarketplaces();
      },
    );
  }
  function retirerMarketplace(m) {
    confirmer(
      `Retirer « ${m.label} » ?`,
      "La marketplace sera retirée, et tous les plugins installés depuis elle seront désinstallés, dans tous tes projets.",
      "Retirer", true,
      async () => {
        const r = await agir("/api/app/plugins/marketplaces/retirer", { nom: m.nom });
        if (r.ok) { app.info = r.message; catalogue = null; } else erreur = r.message;
        await chargerMarketplaces();
        await chargerInstalles();
      },
    );
  }
  function nombre(n) {
    const court = (x, unite) => `${x.toFixed(x >= 10 ? 0 : 1).replace(".", ",").replace(/,0$/, "")} ${unite}`;
    if (n >= 1e6) return court(n / 1e6, "M");
    if (n >= 1e3) return court(n / 1e3, "k");
    return String(n);
  }
  const sansOfficiels = $derived(marketplaces.length > 0 && !marketplaces.some((m) => m.nom === "claude-plugins-official"));
  function ajouterOfficiels() { source = "anthropics/claude-plugins-official"; ajouterMarketplace(); }
</script>

<div class="plugins">
  <nav aria-label="Sections des plugins">
    <button type="button" class="retour" onclick={() => (app.vue = "taches")}>← Retour aux tâches</button>
    {#each sections as [id, nom] (id)}
      <button type="button" class:actif={section === id} onclick={() => (section = id)}>{nom}</button>
    {/each}
    <p class="note">Un plugin ajoute à Claude Code des compétences, des agents ou des outils. Les changements s'appliquent à la <strong>prochaine tâche</strong>.</p>
  </nav>

  <main>
    {#if erreur}
      <div class="erreur" role="alert"><p>{erreur}</p><button type="button" class="btn" onclick={() => (erreur = "")}>Fermer</button></div>
    {/if}

    {#if section === "installes"}
      <h1>Plugins installés</h1>
      <p class="info">Pour le projet <strong>{nomProjet}</strong>. Décoche un plugin pour le couper dans ce projet seulement.</p>
      {#if installes === null}
        <p class="vide" role="status">Lecture des plugins…</p>
      {:else}
        {#if !mesPlugins.length}
          <p class="vide">Aucun plugin installé. Ouvre le <button type="button" class="lien" onclick={() => (section = "catalogue")}>catalogue</button> pour en ajouter.</p>
        {:else}
          <ul class="liste">
            {#each mesPlugins as p (p.id)}
              <li>
                <div class="ligne">
                  <div class="texte">
                    <strong>{p.nom}</strong>
                    <small>{p.marketplace}{p.version && p.version !== "unknown" ? ` · version ${p.version}` : ""} · {p.ici ? (p.portee === "user" ? "installé pour tous tes projets" : "installé pour ce projet") : `installé pour ${p.autres_projets} autre(s) projet(s)`}</small>
                  </div>
                  {#if p.ici}
                    <label class="interrupteur">
                      <input type="checkbox" checked={p.actif} onchange={(e) => basculer(p, e.currentTarget.checked)} />
                      <span>Actif dans ce projet</span>
                    </label>
                    <button type="button" class="btn petit" onclick={() => voirDetails(p)}>{details[p.id]?.donnees ? "Masquer" : "Détails"}</button>
                    <button type="button" class="btn petit rouge" onclick={() => desinstaller(p)}>Désinstaller</button>
                  {:else}
                    <button type="button" class="btn petit bleu" onclick={() => { aInstaller = { id: p.id, nom: p.nom, source: p.marketplace }; partout = false; }}>Installer pour ce projet</button>
                  {/if}
                </div>
                {#if details[p.id]}
                  <div class="details">
                    {#if details[p.id].chargement}Lecture…
                    {:else if details[p.id].message}{details[p.id].message}
                    {:else}
                      <span>Contenu : {resume(details[p.id].donnees)}.</span>
                      <span>≈ {details[p.id].donnees.jetons_permanents} jetons ajoutés au début de chaque tâche{details[p.id].donnees.jetons_permanents > 2000 ? " : c'est beaucoup pour les petits modèles gratuits" : ""}.</span>
                      {#if details[p.id].donnees.lance_du_code}<span class="attention">Ce plugin lance des programmes sur ton Mac (automatismes ou serveurs).</span>{/if}
                    {/if}
                  </div>
                {/if}
              </li>
            {/each}
          </ul>
        {/if}
        {#if geres.length}
          <h2>Fournis par l'application Claude</h2>
          <p class="info">Gérés depuis Claude, pas depuis FCC+.</p>
          <ul class="liste discrete">
            {#each geres as p (p.id)}
              <li><div class="ligne"><div class="texte"><strong>{p.nom}</strong></div><span class="etat">{p.actif ? "Actif" : "Coupé"}</span></div></li>
            {/each}
          </ul>
        {/if}
      {/if}

    {:else if section === "catalogue"}
      <div class="titre">
        <h1>Catalogue</h1>
        <button type="button" class="btn" onclick={actualiser} disabled={actualisation}>{actualisation ? "Actualisation…" : "Actualiser le catalogue"}</button>
      </div>
      <p class="info">Descriptions rédigées par les auteurs, souvent en anglais. Certains plugins demandent un compte ou une clé d'un service payant : FCC+ n'en configure aucun.</p>
      <label class="recherche">
        <span class="sr">Rechercher un plugin</span>
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>
        <input type="search" placeholder="Rechercher (ex. python, sécurité, test, git…)" bind:value={recherche} oninput={surSaisie} />
      </label>
      {#if catalogue}
        <div class="filtres">
          {#each catalogue.marketplaces as m (m.nom)}
            <button type="button" class="puce" class:choisie={filtre === m.nom} aria-pressed={filtre === m.nom} onclick={() => choisirFiltre(m.nom)}>{m.label} · {m.nombre}</button>
          {/each}
        </div>
        <p class="compte" role="status">{chargement ? "Recherche…" : catalogue.total > catalogue.plugins.length ? `${catalogue.total} plugins, les ${catalogue.plugins.length} premiers affichés : précise ta recherche.` : `${catalogue.total} plugin${catalogue.total > 1 ? "s" : ""}`}</p>
        <ul class="liste">
          {#each catalogue.plugins as p (p.id)}
            {@const deja = parId[p.id]}
            <li>
              <div class="ligne">
                <div class="texte">
                  <strong>{p.nom}</strong>
                  <small>{p.source}{p.installations ? ` · ${nombre(p.installations)} installations` : ""}</small>
                  {#if p.description}<span class="description" lang="en">{p.description}</span>{/if}
                </div>
                {#if deja?.ici}
                  <span class="etat">{deja.actif ? "Installé" : "Installé, coupé ici"}</span>
                {:else}
                  <button type="button" class="btn petit bleu" onclick={() => { aInstaller = p; partout = false; }}>Installer</button>
                {/if}
              </div>
            </li>
          {:else}
            <li><p class="vide">Aucun plugin ne correspond à « {recherche} ».</p></li>
          {/each}
        </ul>
      {:else}
        <p class="vide" role="status">Lecture du catalogue… (quelques secondes la première fois)</p>
      {/if}

    {:else}
      <h1>Marketplaces</h1>
      <p class="info">Les catalogues où FCC+ cherche des plugins. Les plugins « Officiels » sont listés par Anthropic, mais leur contenu reste fourni par leurs auteurs.</p>
      <ul class="liste">
        {#each marketplaces as m (m.nom)}
          <li><div class="ligne">
            <div class="texte"><strong>{m.label}</strong><small>{m.source}</small></div>
            {#if m.retirable}<button type="button" class="btn petit rouge" onclick={() => retirerMarketplace(m)}>Retirer</button>{/if}
          </div></li>
        {/each}
      </ul>
      {#if sansOfficiels}
        <div class="officiels">
          <p>Les plugins officiels d'Anthropic ne sont pas encore dans ton catalogue.</p>
          <button type="button" class="btn bleu" onclick={ajouterOfficiels}>Ajouter les plugins officiels</button>
        </div>
      {/if}
      <h2>Ajouter une marketplace communautaire</h2>
      <form class="ajout" onsubmit={(e) => { e.preventDefault(); ajouterMarketplace(); }}>
        <label class="sr" for="source">Dépôt GitHub ou adresse</label>
        <input id="source" type="text" placeholder="auteur/depot  ou  https://…" bind:value={source} />
        <button type="submit" class="btn" disabled={!source.trim()}>Ajouter</button>
      </form>
    {/if}
  </main>
</div>

{#if aInstaller}
  <div class="voile" role="presentation">
    <div class="boite" role="dialog" aria-modal="true" aria-labelledby="inst-titre">
      <h2 id="inst-titre">Installer « {aInstaller.nom} » ?</h2>
      <fieldset>
        <legend class="sr">Pour quels projets</legend>
        <label><input type="radio" name="portee" checked={!partout} onchange={() => (partout = false)} /> <span><strong>Ce projet seulement</strong> ({nomProjet})</span></label>
        <label><input type="radio" name="portee" checked={partout} onchange={() => (partout = true)} /> <span><strong>Tous mes projets</strong> (tu pourras le couper projet par projet)</span></label>
      </fieldset>
      <p class="attention">Un plugin peut lancer des programmes sur ton Mac et lire ton projet. N'installe que ceux dont tu connais l'auteur ou la marketplace.</p>
      <div class="actions">
        <button type="button" class="btn" onclick={() => (aInstaller = null)} disabled={installation}>Annuler</button>
        <button type="button" class="btn bleu" onclick={installer} disabled={installation || !projetCourant()?.existe}>{installation ? "Installation…" : "Installer"}</button>
      </div>
    </div>
  </div>
{/if}

<style>
  .plugins { flex-grow: 1; display: flex; min-width: 0; }
  nav { width: 240px; flex-shrink: 0; border-right: 1px solid var(--bord); padding: 16px 12px; display: flex; flex-direction: column; gap: 4px; }
  nav button { height: 38px; border-radius: 8px; border: none; background: transparent; text-align: left; padding: 0 12px; font-size: 14px; }
  nav .actif { background: var(--actif); font-weight: 600; }
  .retour { color: var(--texte2); margin-bottom: 10px; }
  .note { margin: auto 8px 0; font-size: 12.5px; color: var(--texte3); line-height: 1.5; }
  main { flex-grow: 1; overflow-y: auto; padding: 32px 48px; max-width: 940px; }
  h1 { margin: 0 0 6px; font-size: 24px; }
  h2 { margin: 26px 0 6px; font-size: 16px; }
  .titre { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
  .info { margin: 0 0 16px; font-size: 14px; color: var(--texte2); line-height: 1.5; }
  .vide { color: var(--texte3); font-size: 14px; margin: 0; }
  .lien { border: none; background: none; color: var(--bleu); padding: 0; text-decoration: underline; }
  .erreur { border: 1px solid var(--rouge); border-radius: 10px; padding: 10px 14px; display: flex; gap: 10px; align-items: center; margin-bottom: 16px; }
  .erreur p { margin: 0; flex-grow: 1; color: var(--rouge); font-size: 14px; }
  .liste { list-style: none; margin: 0; padding: 0; border: 1px solid var(--bord); border-radius: 12px; overflow: hidden; }
  .liste li { padding: 12px 16px; border-bottom: 1px solid var(--bord); display: flex; flex-direction: column; gap: 8px; }
  .liste li:last-child { border-bottom: none; }
  .discrete { opacity: .8; }
  .ligne { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
  .texte { display: flex; flex-direction: column; gap: 3px; flex-grow: 1; min-width: 220px; flex-basis: 300px; }
  .texte small { font-size: 12.5px; color: var(--texte3); }
  .description { font-size: 13.5px; color: var(--texte2); line-height: 1.45; }
  .etat { font-size: 13px; color: var(--vert); font-weight: 600; }
  .interrupteur { display: flex; gap: 8px; align-items: center; font-size: 13.5px; }
  .interrupteur input { width: 18px; height: 18px; }
  .petit { height: 32px; padding: 0 12px; font-size: 13px; }
  .details { font-size: 13px; color: var(--texte2); background: var(--lat); border-radius: 8px; padding: 8px 12px; display: flex; flex-direction: column; gap: 3px; }
  .attention { color: #9A5B00; font-size: 13px; margin: 0; line-height: 1.5; }
  :global([data-theme="sombre"]) .attention { color: var(--orange); }
  .recherche { height: 40px; border-radius: 10px; border: 1px solid var(--bord2); background: var(--fond); color: var(--texte2); display: flex; align-items: center; gap: 8px; padding: 0 12px; margin-bottom: 12px; }
  .recherche input { border: none; background: transparent; flex-grow: 1; min-width: 0; outline: none; font-size: 14.5px; }
  .filtres { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 10px; }
  .choisie { background: var(--actif); border-color: var(--bleu); color: var(--texte); font-weight: 600; }
  .compte { font-size: 13px; color: var(--texte3); margin: 0 0 10px; }
  .ajout { display: flex; gap: 8px; }
  .officiels { margin-top: 14px; border: 1px solid var(--bleu); border-radius: 12px; padding: 12px 16px; display: flex; gap: 12px; align-items: center; flex-wrap: wrap; background: var(--actif); }
  .officiels p { margin: 0; flex-grow: 1; font-size: 14px; }
  .ajout input { flex-grow: 1; height: 36px; border: 1px solid var(--bord2); border-radius: 8px; padding: 0 10px; background: var(--fond); }
  .voile { position: fixed; inset: 0; background: rgba(0, 0, 0, 0.35); display: flex; align-items: center; justify-content: center; z-index: 10; }
  .boite { background: var(--fond); border: 1px solid var(--bord); border-radius: 14px; padding: 22px 24px; width: min(500px, 92vw); display: flex; flex-direction: column; gap: 14px; box-shadow: 0 12px 40px rgba(0,0,0,.25); }
  .boite h2 { margin: 0; font-size: 17px; }
  fieldset { border: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 10px; }
  fieldset label { display: flex; gap: 10px; align-items: flex-start; font-size: 14px; line-height: 1.45; }
  fieldset input { margin-top: 3px; }
  .actions { display: flex; justify-content: flex-end; gap: 10px; }
</style>
