<script>
  // Fenêtres par-dessus l'interface : confirmation, aperçu des modifications, message de réussite.
  import { app } from "./etat.svelte.js";

  let enCours = $state(false);

  async function valider() {
    const action = app.confirmation?.action;
    enCours = true;
    try { await action?.(); } finally { enCours = false; app.confirmation = null; }
  }

  const lignes = $derived(
    (app.diff?.texte || "").split("\n").map((ligne) => ({
      ligne,
      type: ligne.startsWith("+++") || ligne.startsWith("---") || ligne.startsWith("diff ") ? "entete"
        : ligne.startsWith("+") ? "plus" : ligne.startsWith("-") ? "moins" : ligne.startsWith("@@") ? "zone" : "egal",
    })),
  );

  $effect(() => {
    if (!app.info) return;
    const t = setTimeout(() => (app.info = null), 5000);
    return () => clearTimeout(t);
  });

  function surTouche(e) {
    if (e.key === "Escape") { app.confirmation = null; app.diff = null; }
  }
</script>

<svelte:window onkeydown={surTouche} />

{#if app.confirmation}
  <div class="voile" role="presentation">
    <div class="boite" role="dialog" aria-modal="true" aria-labelledby="conf-titre">
      <h2 id="conf-titre">{app.confirmation.titre}</h2>
      <p>{app.confirmation.texte}</p>
      <div class="actions">
        <button type="button" class="btn" onclick={() => (app.confirmation = null)} disabled={enCours}>Annuler</button>
        <button type="button" class="btn {app.confirmation.danger ? 'danger' : 'bleu'}" onclick={valider} disabled={enCours}>
          {enCours ? "En cours…" : app.confirmation.bouton}
        </button>
      </div>
    </div>
  </div>
{/if}

{#if app.diff}
  <div class="voile" role="presentation">
    <div class="boite large" role="dialog" aria-modal="true" aria-labelledby="diff-titre">
      <div class="haut"><h2 id="diff-titre">{app.diff.titre}</h2><button type="button" class="btn" onclick={() => (app.diff = null)}>Fermer</button></div>
      <div class="diff">
        {#each lignes as l, i (i)}<div class={l.type}>{l.ligne || " "}</div>{/each}
      </div>
    </div>
  </div>
{/if}

{#if app.info}
  <div class="toast" role="status">{app.info}</div>
{/if}

<style>
  .voile { position: fixed; inset: 0; background: rgba(0, 0, 0, 0.35); display: flex; align-items: center; justify-content: center; z-index: 10; }
  .boite { background: var(--fond); color: var(--texte); border: 1px solid var(--bord); border-radius: 14px; padding: 22px 24px; width: min(480px, 92vw); display: flex; flex-direction: column; gap: 12px; box-shadow: 0 12px 40px rgba(0,0,0,.25); }
  .boite.large { width: min(960px, 94vw); max-height: 86vh; }
  h2 { margin: 0; font-size: 17px; }
  p { margin: 0; font-size: 14px; line-height: 1.55; color: var(--texte2); }
  .actions { display: flex; justify-content: flex-end; gap: 10px; margin-top: 6px; }
  .danger { background: var(--rouge); border-color: var(--rouge); color: #fff; font-weight: 600; }
  .haut { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
  .diff { overflow: auto; font-family: "JetBrains Mono", Menlo, monospace; font-size: 12.5px; line-height: 1.6; background: var(--code); border-radius: 8px; padding: 8px 0; }
  .diff div { padding: 0 12px; white-space: pre; }
  .plus { background: var(--plus); } .moins { background: var(--moins); }
  .entete { color: var(--texte2); font-weight: 600; } .zone { color: var(--bleu); } .egal { color: var(--texte3); }
  .toast { position: fixed; bottom: 24px; left: 50%; transform: translateX(-50%); background: var(--texte); color: var(--fond); padding: 10px 18px; border-radius: 999px; font-size: 14px; z-index: 11; }
</style>
