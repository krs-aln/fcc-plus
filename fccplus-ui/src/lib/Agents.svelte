<script>
  import { app, arreter, arreterAgent, voirCopie, fusionnerCopie, abandonnerCopie } from "./etat.svelte.js";

  const principal = $derived(app.parAgent["principal"]);
  const sousAgent = $derived(app.parAgent["sous-agent"]);
  const remplissage = $derived(app.quota.max ? Math.min(100, Math.round((app.quota.requetes / app.quota.max) * 100)) : 0);

  function couleur(statut) {
    if (statut === "En cours") return "var(--bleu)";
    if (statut === "Terminé") return "var(--vert)";
    if (statut === "Échec") return "var(--rouge)";
    return "var(--orange)";
  }
</script>

<aside aria-label="Agents en cours">
  <h2>Agents en cours</h2>

  {#if app.enCours || app.agents.length}
    <div class="agent">
      <div class="haut">
        <span class="point" style="background:{app.enCours ? 'var(--bleu)' : 'var(--vert)'}"></span>
        <span class="nom">Agent principal</span>
        {#if app.enCours}
          <button type="button" class="stop" aria-label="Arrêter la tâche" onclick={arreter}><svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><rect x="5" y="5" width="14" height="14" rx="2"/></svg></button>
        {/if}
      </div>
      <div class="tache">{app.titre || "Tâche en cours"}</div>
      <div class="meta">{principal ? `${principal.modele} · rôle ${principal.role}` : "Modèle choisi par FCC+"} · {app.enCours ? "En cours" : "Terminé"}</div>
    </div>
    {#each app.agents as a (a.id)}
      <div class="agent">
        <div class="haut">
          <span class="point" style="background:{couleur(a.statut)}"></span>
          <span class="nom">{a.nom}</span>
          {#if a.statut === "En cours"}
            <button type="button" class="stop" aria-label="Arrêter {a.nom}" onclick={() => arreterAgent(a.id)}><svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><rect x="5" y="5" width="14" height="14" rx="2"/></svg></button>
          {/if}
        </div>
        <div class="tache">{a.tache}</div>
        <div class="meta">{sousAgent ? sousAgent.modele : "Modèle choisi par FCC+"} · {a.statut}{a.outil ? ` · ${a.outil}` : ""}</div>
      </div>
    {/each}
  {:else}
    <p class="vide">Aucun agent ne travaille. Lance une tâche pour les voir ici.</p>
  {/if}

  {#if app.copies.length}
    <h2 class="copies-titre">Copies à valider</h2>
    <p class="aide">Travail des agents, prêt à être ajouté à ton projet.</p>
    {#each app.copies as c (c.chemin)}
      <div class="agent copie">
        <div class="haut">
          <span class="point" style="background:{c.en_cours ? 'var(--bleu)' : 'var(--orange)'}"></span>
          <span class="nom" title={c.branche}>{c.nom}</span>
        </div>
        <div class="tache">{c.fichiers.slice(0, 3).join(", ")}{c.fichiers.length > 3 ? ` et ${c.fichiers.length - 3} autre(s)` : ""}</div>
        <div class="meta"><span class="plus">+{c.plus}</span> <span class="moins">−{c.moins}</span>{c.en_cours ? " · agent encore au travail" : ""}</div>
        <div class="boutons">
          <button type="button" class="btn petit" onclick={() => voirCopie(c)}>Voir</button>
          <button type="button" class="btn petit bleu" disabled={c.en_cours} onclick={() => fusionnerCopie(c)}>Fusionner</button>
          <button type="button" class="btn petit" disabled={c.en_cours} onclick={() => abandonnerCopie(c)}>Abandonner</button>
        </div>
      </div>
    {/each}
  {/if}

  <div class="quota">
    <div class="ligne"><span>Quota NVIDIA</span><span>{app.quota.requetes} / {app.quota.max} req. par minute</span></div>
    <div class="jauge" role="meter" aria-label="Quota NVIDIA utilisé" aria-valuemin="0" aria-valuemax={app.quota.max} aria-valuenow={app.quota.requetes}>
      <div style="width:{remplissage}%;background:{remplissage > 85 ? 'var(--orange)' : 'var(--bleu)'}"></div>
    </div>
    <p>File : agent principal d'abord, puis sous-agents</p>
  </div>
</aside>

<style>
  aside { width: 300px; flex-shrink: 0; border-left: 1px solid var(--bord); background: var(--lat); padding: 18px 16px; display: flex; flex-direction: column; gap: 12px; overflow-y: auto; }
  h2 { margin: 0; font-size: 14px; font-weight: 600; }
  .agent { border: 1px solid var(--bord); border-radius: 10px; background: var(--fond); padding: 12px; display: flex; flex-direction: column; gap: 5px; }
  .haut { display: flex; align-items: center; gap: 8px; }
  .point { width: 10px; height: 10px; border-radius: 50%; flex-shrink: 0; }
  .nom { font-size: 14px; font-weight: 600; flex-grow: 1; }
  .stop { width: 28px; height: 28px; border-radius: 6px; border: 1px solid var(--bord); background: transparent; color: var(--texte2); display: flex; align-items: center; justify-content: center; }
  .tache { font-size: 13px; color: var(--texte2); }
  .meta { font-size: 12px; color: var(--texte3); }
  .vide { font-size: 13px; color: var(--texte3); margin: 0; }
  .copies-titre { margin-top: 8px; }
  .aide { margin: -6px 0 0; font-size: 12px; color: var(--texte3); }
  .boutons { display: flex; gap: 6px; margin-top: 4px; flex-wrap: wrap; }
  .petit { height: 30px; padding: 0 10px; font-size: 12.5px; }
  .plus { color: var(--vert); font-weight: 600; } .moins { color: var(--rouge); font-weight: 600; }
  .quota { margin-top: auto; border-top: 1px solid var(--bord); padding-top: 14px; display: flex; flex-direction: column; gap: 8px; }
  .ligne { display: flex; justify-content: space-between; font-size: 13px; } .ligne span:first-child { font-weight: 600; } .ligne span:last-child { color: var(--texte2); }
  .jauge { height: 6px; border-radius: 3px; background: var(--bord); overflow: hidden; } .jauge div { height: 6px; border-radius: 3px; }
  .quota p { margin: 0; font-size: 12px; color: var(--texte3); }
</style>
