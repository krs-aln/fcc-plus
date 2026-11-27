<script>
  import { versHtml, brancherCopie } from "./markdown.js";
  import Diff from "./Diff.svelte";

  let { message } = $props();

  const refusee = (texte) => /refus|denied|rejected/i.test(texte || "");
</script>

{#if message.role === "user"}
  <div class="utilisateur">
    {#each message.blocs as b, i (i)}
      {#if b.k === "texte"}<p>{b.texte}</p>
      {:else if b.k === "piece"}<span class="piece">Pièce jointe : {b.nom}</span>
      {:else if b.k === "image"}<span class="piece">Image jointe</span>{/if}
    {/each}
  </div>
{:else if message.role === "outil"}
  {#each message.blocs as b, i (i)}
    {#if b.k === "resultat" && b.erreur}
      <details class="resultat erreur"><summary>{refusee(b.apercu) ? "Action refusée" : "L'action a échoué"}</summary><pre>{b.apercu}</pre></details>
    {/if}
  {/each}
{:else}
  <div class="assistant" use:brancherCopie>
    {#each message.blocs as b, i (i)}
      {#if b.k === "texte"}
        <div class="md">{@html versHtml(b.texte)}</div>
      {:else if b.k === "outil"}
        <div class="outil">
          <div class="titre">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18v3h3l6.3-6.3a4 4 0 0 0 5.4-5.4l-2.5 2.5-2.4-.6-.6-2.4z"/></svg>
            <span>{b.resume}</span>
          </div>
          {#if b.commande}<code class="commande">{b.commande}</code>{/if}
          {#if b.diff}<Diff diff={b.diff} />{/if}
        </div>
      {/if}
    {/each}
  </div>
{/if}

<style>
  .utilisateur { align-self: flex-end; max-width: 75%; background: var(--bulle); border-radius: 14px; padding: 10px 16px; line-height: 1.55; display: flex; flex-direction: column; gap: 6px; }
  .utilisateur p { margin: 0; white-space: pre-wrap; }
  .piece { font-size: 12.5px; color: var(--texte2); }
  .assistant { display: flex; flex-direction: column; gap: 10px; }
  .outil { border: 1px solid var(--bord); border-radius: 10px; overflow: hidden; font-size: 13px; }
  .titre { display: flex; gap: 8px; align-items: center; padding: 8px 14px; background: var(--lat); color: var(--texte2); }
  .commande { display: block; padding: 6px 14px; background: var(--code); font-size: 12.5px; white-space: pre-wrap; border-top: 1px solid var(--bord); }
  .resultat { font-size: 12.5px; color: var(--rouge); }
  .resultat pre { white-space: pre-wrap; background: var(--code); padding: 8px; border-radius: 6px; color: var(--texte2); max-height: 200px; overflow: auto; }
</style>
