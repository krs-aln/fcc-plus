<script>
  import { tick } from "svelte";
  import { app, envoyer, arreter, repondre, ajouterPieces, changerMaxAgents, projetCourant, activerGit } from "./etat.svelte.js";
  import { versHtml } from "./markdown.js";
  import Message from "./Message.svelte";

  let texte = $state("");
  let survol = $state(false);
  let fil = $state();
  let selecteurFichiers = $state();

  $effect(() => {
    // Défile vers le bas quand la conversation avance.
    app.messages.length; app.brouillon; app.permissions.length;
    tick().then(() => fil && (fil.scrollTop = fil.scrollHeight));
  });

  async function soumettre() {
    if (await envoyer(texte)) texte = "";
  }
  function surTouche(e) {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); soumettre(); }
  }
  function surDepot(e) {
    e.preventDefault();
    survol = false;
    if (e.dataTransfer?.files?.length) ajouterPieces([...e.dataTransfer.files]);
  }
</script>

<main
  class:survol
  ondragover={(e) => { e.preventDefault(); survol = true; }}
  ondragleave={() => (survol = false)}
  ondrop={surDepot}
>
  <header>
    <h1>{app.titre || "Nouvelle tâche"}</h1>
    {#if app.secretsMasques > 0}
      <span class="secrets" title="Le filtre anti-secrets a masqué ces valeurs avant l'envoi au modèle">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="var(--vert)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l7 3v6c0 4.5-3 8-7 9-4-1-7-4.5-7-9V6z"/><path d="M9 12l2 2 4-4"/></svg>
        {app.secretsMasques} secret{app.secretsMasques > 1 ? "s" : ""} masqué{app.secretsMasques > 1 ? "s" : ""} avant l'envoi
      </span>
    {/if}
    <button type="button" class="btn" onclick={() => (app.panneau = !app.panneau)}>{app.panneau ? "Masquer les agents" : "Afficher les agents"}</button>
  </header>

  <div class="fil" bind:this={fil}>
    <div class="colonne">
      {#if !app.messages.length && !app.brouillon}
        <div class="accueil">
          <h2>Que veux-tu faire dans <span>{app.projets.find((p) => p.chemin === app.projet)?.nom || "ce projet"}</span> ?</h2>
          <p>Décris ta tâche en français. Tu peux glisser des images ou des fichiers ici.</p>
        </div>
      {/if}
      {#if projetCourant() && projetCourant().existe && !projetCourant().git}
        <div class="sans-git" role="note">
          <p>Ce projet n'utilise pas Git : l'équipe d'agents ne peut pas travailler dans des copies séparées, Claude Code travaillera seul, directement dans tes fichiers.</p>
          <button type="button" class="btn" onclick={activerGit}>Activer Git</button>
        </div>
      {/if}
      {#each app.messages as m, i (i)}<Message message={m} />{/each}
      {#if app.brouillon}<div class="md">{@html versHtml(app.brouillon)}</div>{/if}
      {#if app.enCours && !app.brouillon && !app.permissions.length}<p class="attente" role="status">Claude Code travaille…</p>{/if}

      {#each app.permissions as p (p.id)}
        <section class="permission" aria-labelledby="perm-{p.id}">
          <div class="perm-titre">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#B26A00" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 9v4M12 17h.01"/><path d="M10.3 3.9L1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/></svg>
            <h2 id="perm-{p.id}">{p.titre}</h2>
          </div>
          {#if p.commande}<code>{p.commande}</code>{:else}<p>{p.resume}</p>{/if}
          {#if p.fichier}<p class="detail">Fichier : {p.fichier}</p>{/if}
          <div class="choix">
            <button type="button" class="btn bleu" onclick={() => repondre(p, "once")}>Autoriser une fois</button>
            <button type="button" class="btn" onclick={() => repondre(p, "always")}>Toujours pour ce projet</button>
            <button type="button" class="btn rouge" onclick={() => repondre(p, "deny")}>Refuser</button>
          </div>
        </section>
      {/each}

      {#if app.erreur}
        <div class="erreur" role="alert">
          <p>{app.erreur.message}</p>
          {#if app.erreur.action === "reglages"}<button type="button" class="btn" onclick={() => (app.vue = "reglages")}>Ouvrir les Réglages</button>{/if}
          <button type="button" class="btn" onclick={() => (app.erreur = null)}>Fermer</button>
        </div>
      {/if}
    </div>
  </div>

  <form class="saisie" onsubmit={(e) => { e.preventDefault(); soumettre(); }}>
    {#if app.pieces.length}
      <div class="pieces">
        {#each app.pieces as p, i (i)}
          <span class="puce">{p.nom} <button type="button" aria-label="Retirer {p.nom}" onclick={() => app.pieces.splice(i, 1)}>×</button></span>
        {/each}
      </div>
    {/if}
    <label for="saisie" class="sr">Ta demande</label>
    <textarea id="saisie" rows="2" placeholder="Décris ta tâche… (glisse ici des images ou des fichiers)" bind:value={texte} onkeydown={surTouche}></textarea>
    <div class="outils">
      <input type="file" multiple class="sr" bind:this={selecteurFichiers} onchange={(e) => { ajouterPieces([...e.currentTarget.files]); e.currentTarget.value = ""; }} />
      <button type="button" class="carre" aria-label="Joindre un fichier" onclick={() => selecteurFichiers.click()}>
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 11.5l-8.6 8.6a5 5 0 0 1-7.1-7.1l8.6-8.6a3.3 3.3 0 0 1 4.7 4.7l-8.6 8.6a1.7 1.7 0 0 1-2.4-2.4l7.9-7.9"/></svg>
      </button>
      <label class="sr" for="modele">Modèle</label>
      <select id="modele" class="puce" bind:value={app.modele}>
        {#each app.modeles as m (m.id)}<option value={m.id}>Modèle : {m.label}</option>{/each}
      </select>
      <label class="sr" for="agents">Agents en parallèle</label>
      <select id="agents" class="puce" value={app.maxAgents} onchange={(e) => changerMaxAgents(Number(e.currentTarget.value))}>
        {#each [1, 2, 3, 4] as n (n)}<option value={n}>Agents : jusqu'à {n}</option>{/each}
      </select>
      <span class="espace"></span>
      {#if app.enCours}<button type="button" class="btn" onclick={arreter}>Arrêter ⌘.</button>{/if}
      <button type="submit" class="carre bleu" aria-label="Envoyer" disabled={!texte.trim() || app.envoiEnCours || app.enCours}>
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 19V5M5 12l7-7 7 7"/></svg>
      </button>
    </div>
  </form>
</main>

<style>
  main { flex-grow: 1; display: flex; flex-direction: column; min-width: 0; }
  main.survol { outline: 2px dashed var(--bleu); outline-offset: -8px; }
  header { height: 52px; flex-shrink: 0; display: flex; align-items: center; gap: 12px; padding: 0 24px; border-bottom: 1px solid var(--bord); }
  h1 { margin: 0; font-size: 16px; font-weight: 600; flex-grow: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .secrets { font-size: 12px; color: var(--texte2); display: flex; gap: 6px; align-items: center; }
  .fil { flex-grow: 1; overflow-y: auto; padding: 28px 0; }
  .colonne { max-width: 780px; margin: 0 auto; padding: 0 32px; display: flex; flex-direction: column; gap: 20px; }
  .accueil { margin-top: 12vh; text-align: center; color: var(--texte2); }
  .accueil h2 { font-size: 24px; color: var(--texte); margin: 0 0 8px; } .accueil h2 span { color: var(--bleu); }
  .attente { color: var(--texte3); font-size: 14px; margin: 0; }
  .sans-git { border: 1px solid var(--bord); border-radius: 10px; padding: 12px 16px; display: flex; gap: 12px; align-items: center; background: var(--lat); }
  .sans-git p { margin: 0; font-size: 13.5px; color: var(--texte2); flex-grow: 1; }
  .permission { border: 1.5px solid var(--orange); border-radius: 12px; padding: 16px 18px; background: var(--alerte); display: flex; flex-direction: column; gap: 10px; }
  .perm-titre { display: flex; gap: 10px; align-items: center; } .perm-titre h2 { margin: 0; font-size: 15px; }
  .permission code { background: var(--code); border-radius: 6px; padding: 8px 12px; font-size: 13px; white-space: pre-wrap; }
  .permission p { margin: 0; font-size: 14px; } .detail { color: var(--texte2); font-size: 13px !important; }
  .choix { display: flex; gap: 10px; flex-wrap: wrap; } .choix .btn { height: 40px; }
  .erreur { border: 1px solid var(--rouge); border-radius: 10px; padding: 12px 16px; display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
  .erreur p { margin: 0; flex-grow: 1; color: var(--rouge); font-size: 14px; }
  .saisie { margin: 0 auto 20px; width: calc(100% - 64px); max-width: 780px; border: 1px solid var(--bord2); border-radius: 14px; padding: 12px 14px; display: flex; flex-direction: column; gap: 10px; background: var(--fond); }
  textarea { border: none; resize: none; background: transparent; line-height: 1.5; outline: none; }
  .outils { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .espace { flex-grow: 1; }
  .carre { width: 36px; height: 36px; border-radius: 8px; border: 1px solid var(--bord); background: transparent; display: flex; align-items: center; justify-content: center; color: var(--texte2); }
  .carre.bleu { background: var(--bleu); border-color: var(--bleu); color: #fff; }
  .pieces { display: flex; gap: 6px; flex-wrap: wrap; }
  .pieces .puce { display: inline-flex; align-items: center; gap: 6px; }
  .pieces button { border: none; background: none; font-size: 15px; color: var(--texte2); }
  select.puce { padding-right: 8px; }
</style>
