<script>
  import { onMount } from "svelte";
  import { app, demarrer, nouvelleTache, arreterTout } from "./lib/etat.svelte.js";
  import Barre from "./lib/Barre.svelte";
  import Conversation from "./lib/Conversation.svelte";
  import Agents from "./lib/Agents.svelte";
  import Reglages from "./lib/Reglages.svelte";
  import Plugins from "./lib/Plugins.svelte";
  import Fenetres from "./lib/Fenetres.svelte";

  let systemeSombre = $state(window.matchMedia("(prefers-color-scheme: dark)").matches);
  const theme = $derived(app.theme === "systeme" ? (systemeSombre ? "sombre" : "clair") : app.theme);
  $effect(() => { document.documentElement.dataset.theme = theme; });

  onMount(() => {
    demarrer();
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const suivre = (e) => (systemeSombre = e.matches);
    media.addEventListener("change", suivre);
    return () => media.removeEventListener("change", suivre);
  });

  // Raccourcis : ⌘N nouvelle tâche, ⌘K recherche, ⌘. arrêter les agents.
  function raccourcis(e) {
    if (!(e.metaKey || e.ctrlKey)) return;
    if (e.key === "n") { e.preventDefault(); nouvelleTache(); }
    else if (e.key === "k") { e.preventDefault(); app.vue = "taches"; document.getElementById("recherche")?.focus(); }
    else if (e.key === ".") { e.preventDefault(); arreterTout(); }
  }
</script>

<svelte:window onkeydown={raccourcis} />

<Fenetres />

<div class="fenetre">
  {#if !app.connecte}
    <div class="bandeau" role="status">Connexion à FCC+ en cours… Si cela dure, relance la commande <code>fccplus</code>.</div>
  {/if}
  <div class="corps">
    <Barre />
    {#if app.vue === "reglages"}
      <Reglages />
    {:else if app.vue === "plugins"}
      <Plugins />
    {:else}
      <Conversation />
      {#if app.panneau}<Agents />{/if}
    {/if}
  </div>
</div>

<style>
  .fenetre { height: 100%; display: flex; flex-direction: column; }
  .corps { flex-grow: 1; display: flex; min-height: 0; }
  .bandeau { padding: 8px 16px; background: var(--alerte); font-size: 13px; color: var(--texte2); border-bottom: 1px solid var(--bord); }
</style>
