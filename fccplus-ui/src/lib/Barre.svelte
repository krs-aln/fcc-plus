<script>
  import { app, nouvelleTache, ouvrirConversation, choisirProjet, ajouterProjet } from "./etat.svelte.js";

  let ajout = $state(false);
  let chemin = $state("");
  let erreurAjout = $state("");

  const filtres = $derived(
    app.historique.filter((h) => !app.recherche || (h.titre || "").toLowerCase().includes(app.recherche.toLowerCase()))
  );

  function groupe(item) {
    if (!item.modifie) return "En cours";
    const jours = Math.floor((Date.now() - item.modifie) / 86400000);
    return jours < 1 ? "Aujourd'hui" : jours < 2 ? "Hier" : jours < 7 ? "Cette semaine" : "Plus ancien";
  }
  const groupes = $derived.by(() => {
    const liste = [];
    for (const item of filtres) {
      const nom = groupe(item);
      let g = liste.find((x) => x.nom === nom);
      if (!g) { g = { nom, items: [] }; liste.push(g); }
      g.items.push(item);
    }
    return liste;
  });

  async function valider() {
    erreurAjout = (await ajouterProjet(chemin.trim())) || "";
    if (!erreurAjout) { ajout = false; chemin = ""; }
  }
</script>

<nav aria-label="Projets et historique">
  <button type="button" class="nouvelle" onclick={nouvelleTache}>
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>
    Nouvelle tâche <span class="raccourci">⌘N</span>
  </button>
  <label class="recherche">
    <span class="sr">Rechercher dans l'historique</span>
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>
    <input id="recherche" type="search" placeholder="Rechercher" bind:value={app.recherche} />
    <span class="raccourci">⌘K</span>
  </label>

  <section>
    <h2>Projets</h2>
    {#each app.projets as p (p.chemin)}
      <button type="button" class="ligne" class:actif={p.chemin === app.projet} onclick={() => choisirProjet(p.chemin)} title={p.chemin}>
        {p.nom}{#if !p.existe} (introuvable){/if}
      </button>
    {/each}
    {#if ajout}
      <form class="ajout" onsubmit={(e) => { e.preventDefault(); valider(); }}>
        <label class="sr" for="chemin">Chemin du dossier</label>
        <input id="chemin" type="text" placeholder="~/Projets/mon-site" bind:value={chemin} />
        <button type="submit" class="btn">Ajouter</button>
      </form>
      {#if erreurAjout}<p class="erreur" role="alert">{erreurAjout}</p>{/if}
    {:else}
      <button type="button" class="ligne discret" onclick={() => (ajout = true)}>+ Ajouter un dossier</button>
    {/if}
  </section>

  <section class="historique">
    {#each groupes as g (g.nom)}
      <h2>{g.nom}</h2>
      {#each g.items as item (item.cle)}
        <button type="button" class="ligne" class:actif2={item.cle === app.cle} onclick={() => ouvrirConversation(item)}>
          {#if item.statut === "en_cours"}<span class="point" aria-label="En cours"></span>{/if}
          {item.titre}
        </button>
      {/each}
    {:else}
      <p class="vide">{app.recherche ? "Aucune tâche ne correspond." : "Aucune tâche dans ce projet pour l'instant."}</p>
    {/each}
  </section>

  <button type="button" class="ligne reglages" class:actif={app.vue === "plugins"} onclick={() => (app.vue = app.vue === "plugins" ? "taches" : "plugins")}>
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 3v4M15 3v4M7 7h10v4a5 5 0 0 1-10 0z"/><path d="M12 16v5"/></svg>
    Plugins
  </button>
  <button type="button" class="ligne" class:actif={app.vue === "reglages"} onclick={() => (app.vue = app.vue === "reglages" ? "taches" : "reglages")}>
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M4.2 4.2l2.1 2.1M17.7 17.7l2.1 2.1M2 12h3M19 12h3M4.2 19.8l2.1-2.1M17.7 6.3l2.1-2.1"/></svg>
    Réglages
  </button>
</nav>

<style>
  nav { width: 264px; flex-shrink: 0; background: var(--lat); border-right: 1px solid var(--bord); padding: 16px 12px; display: flex; flex-direction: column; gap: 14px; overflow-y: auto; }
  .nouvelle { height: 40px; border-radius: 8px; border: none; background: var(--bleu); color: #fff; font-size: 14px; font-weight: 600; display: flex; align-items: center; justify-content: center; gap: 8px; }
  .raccourci { font-size: 12px; opacity: .75; }
  .recherche { height: 36px; border-radius: 8px; border: 1px solid var(--bord); background: var(--fond); color: var(--texte2); display: flex; align-items: center; gap: 8px; padding: 0 10px; font-size: 13px; }
  .recherche input { border: none; background: transparent; flex-grow: 1; min-width: 0; outline: none; }
  section { display: flex; flex-direction: column; gap: 2px; }
  .historique { flex-grow: 1; }
  h2 { font-size: 12px; font-weight: 600; color: var(--texte3); padding: 8px 8px 4px; margin: 0; text-transform: uppercase; letter-spacing: .02em; }
  .ligne { min-height: 34px; border-radius: 6px; border: none; background: transparent; color: var(--texte2); font-size: 13.5px; text-align: left; padding: 6px 10px; display: flex; gap: 8px; align-items: center; }
  .ligne:hover { background: var(--actif2); }
  .actif { background: var(--actif); color: var(--texte); font-weight: 600; }
  .actif2 { background: var(--actif2); color: var(--texte); }
  .discret { color: var(--texte3); }
  .point { width: 8px; height: 8px; border-radius: 50%; background: var(--bleu); flex-shrink: 0; }
  .ajout { display: flex; gap: 6px; padding: 4px; }
  .ajout input { flex-grow: 1; min-width: 0; height: 34px; border: 1px solid var(--bord2); border-radius: 6px; padding: 0 8px; background: var(--fond); font-size: 13px; }
  .erreur { color: var(--rouge); font-size: 12.5px; margin: 0 8px; }
  .vide { font-size: 13px; color: var(--texte3); margin: 4px 8px; }
  .reglages { margin-top: auto; }
</style>
