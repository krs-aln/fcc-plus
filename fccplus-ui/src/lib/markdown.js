// Markdown des réponses -> HTML sûr (DOMPurify retire tout script ou lien piégé).
import { Marked } from "marked";
import DOMPurify from "dompurify";
import hljs from "highlight.js/lib/common";

const marked = new Marked({
  gfm: true,
  breaks: false,
  renderer: {
    code({ text, lang }) {
      const langue = lang && hljs.getLanguage(lang) ? lang : "";
      const colore = langue ? hljs.highlight(text, { language: langue }).value : hljs.highlightAuto(text).value;
      const nom = langue || "code";
      return `<div class="bloc-code"><div class="bloc-entete"><span>${nom}</span><button type="button" class="copier" data-copier>Copier</button></div><pre><code class="hljs">${colore}</code></pre></div>`;
    },
  },
});

export function versHtml(texte) {
  const html = marked.parse(texte || "");
  return DOMPurify.sanitize(html, { ADD_ATTR: ["data-copier", "target"] });
}

// Bouton « Copier » des blocs de code (délégation d'événement).
export function brancherCopie(noeud) {
  function surClic(e) {
    const bouton = e.target.closest?.("[data-copier]");
    if (!bouton) return;
    const code = bouton.closest(".bloc-code")?.querySelector("code")?.innerText || "";
    navigator.clipboard.writeText(code).then(() => {
      bouton.textContent = "Copié";
      setTimeout(() => (bouton.textContent = "Copier"), 1500);
    });
  }
  noeud.addEventListener("click", surClic);
  return { destroy: () => noeud.removeEventListener("click", surClic) };
}
