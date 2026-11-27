<script>
  import { diffLines } from "diff";

  let { diff } = $props();
  let ouvert = $state(false);

  const lignes = $derived.by(() => {
    const resultat = [];
    for (const part of diffLines(diff.avant || "", diff.apres || "")) {
      const type = part.added ? "plus" : part.removed ? "moins" : "egal";
      for (const ligne of part.value.replace(/\n$/, "").split("\n")) resultat.push({ type, ligne });
    }
    return resultat;
  });
  const ajouts = $derived(lignes.filter((l) => l.type === "plus").length);
  const retraits = $derived(lignes.filter((l) => l.type === "moins").length);
  const visibles = $derived(ouvert ? lignes : lignes.filter((l) => l.type !== "egal").slice(0, 12));
</script>

<div class="diff">
  <button type="button" class="entete" onclick={() => (ouvert = !ouvert)} aria-expanded={ouvert}>
    <span class="fichier">{diff.fichier}</span>
    <span class="plus">+{ajouts}</span>
    <span class="moins">−{retraits}</span>
    <span class="voir">{ouvert ? "Réduire" : "Tout voir"}</span>
  </button>
  <div class="lignes">
    {#each visibles as l, i (i)}
      <div class={l.type}><span aria-hidden="true">{l.type === "plus" ? "+" : l.type === "moins" ? "−" : " "}</span>{l.ligne}</div>
    {/each}
  </div>
</div>

<style>
  .diff { border-top: 1px solid var(--bord); }
  .entete { all: unset; box-sizing: border-box; width: 100%; display: flex; gap: 10px; align-items: center; padding: 6px 14px; font-size: 12.5px; cursor: pointer; }
  .fichier { flex-grow: 1; font-family: "JetBrains Mono", Menlo, monospace; color: var(--texte2); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .plus { color: var(--vert); font-weight: 600; } .moins { color: var(--rouge); font-weight: 600; }
  .voir { color: var(--bleu); }
  .lignes { font-family: "JetBrains Mono", Menlo, monospace; font-size: 12.5px; line-height: 1.65; background: var(--code); padding: 6px 0; max-height: 420px; overflow: auto; }
  .lignes div { padding: 0 14px; white-space: pre; }
  .lignes span { display: inline-block; width: 16px; color: var(--texte3); }
  .lignes .plus { background: var(--plus); color: var(--texte); font-weight: 400; }
  .lignes .moins { background: var(--moins); color: var(--texte); font-weight: 400; }
  .lignes .egal { color: var(--texte3); }
</style>
