# FCC+ — Cahier des charges (CLAUDE.md)

> À placer à la racine du fork `fcc-plus`. Claude Code le lit au début de chaque session.
> Version du 26/11/2026. Source : https://claude.ai/artifact/2M886CKtbd51VRoUjaF6fr

## Consignes pour Claude Code

- Langue : réponses, interface et messages d'erreur **en français**, sans jargon.
- Travailler **phase par phase** (voir « Feuille de route »). Ne jamais attaquer une phase avant que la précédente soit testée et validée par l'utilisateur.
- Chaque fonction nouvelle = **un module isolé + ses tests**. Ne pas modifier le code d'origine de FCC sauf nécessité, pour pouvoir suivre les mises à jour du projet amont.
- Toute action irréversible (suppression de fichiers, push GitHub, installation système) demande confirmation.
- Ne jamais écrire de clé API ou de secret en clair dans un fichier versionné. Secrets → Trousseau macOS.
- Règle absolue : **aucune API payante**. Uniquement des offres gratuites officielles (par clé API) ou des modèles open source.
- Vérifier les versions actuelles des dépendances (Claude Agent SDK, FreeLLMAPI, FCC, Tauri) avant de coder contre leur API : elles évoluent vite.

## Objectif et principes

FCC+ est une version améliorée de Free Claude Code (FCC) pour coder avec plusieurs agents spécialisés en parallèle, sur des modèles gratuits (NVIDIA NIM et autres offres gratuites), depuis une interface aussi simple que Claude Desktop.

- **Puissant** : le bon modèle pour chaque tâche, choisi automatiquement (texte, image, code, raisonnement).
- **Sobre** : léger sur le Mac, aucun modèle lourd en local par défaut, pas d'Electron.
- **Facile** : une commande pour installer, un assistant pour configurer, zéro `.env` à éditer à la main.
- **Lisible** : interface claire inspirée de Claude Desktop, en français.
- **Sûr** : aucun secret (clés IBKR, mots de passe) ne part chez un fournisseur de modèles.

## Point de départ

- Projet amont : https://github.com/Alishahryar1/free-claude-code (Python, FastAPI, licence AGPL v3 — usage perso libre ; si redistribué ou proposé en ligne, le code doit être publié sous AGPL).
- FCC fournit déjà : proxy vers ~30 fournisseurs, un modèle par niveau Claude Code (`MODEL`, `MODEL_OPUS`, `MODEL_SONNET`, `MODEL_HAIKU`), limites de débit et concurrence réglables, interface Admin web, lanceur macOS, lanceurs `fcc-claude` etc.
- Manquent : routage par contenu (images), secours entre modèles, file d'attente partagée, protection des secrets, interface de travail.

## Architecture retenue (option B)

```
Interface FCC+ (Tauri) ──► Claude Code (Agent SDK, flux JSON)
                                │
                                ▼
                        Proxy FCC+ (fork FCC, Python)
                                │
              ┌─────────────────┼──────────────────┐
              ▼                 ▼                  ▼
        NVIDIA NIM        FreeLLMAPI          Ollama (option)
                     (offres gratuites agrégées,
                      bascule automatique, MIT)
```

- **FCC reste le moteur** (entrée de Claude Code). **FreeLLMAPI** (https://github.com/tashfeenahmed/freellmapi, TypeScript/Node 20+, MIT) est branché comme un fournisseur compatible OpenAI.
- **OmniRoute écarté pour l'instant** (plus lourd ; modes cookies / comptes d'abonnement / « furtivité TLS » risqués). Passage possible plus tard sans toucher à l'interface ni aux agents.
- **Plugins Claude Code** : fonctionnent tels quels (ils s'installent dans Claude Code). Marketplace officielle : https://github.com/anthropics/claude-plugins-official.

## Phase 1 — Améliorations du moteur (proxy)

| # | Module | Comportement | Critère d'acceptation |
|---|---|---|---|
| 1 | Routage vision | Requête contenant une image → modèle de vision (ex. Nemotron 3.5 Super VL, Gemma 3, Llama 4 Maverick) ; sinon modèle texte | Un PNG envoyé depuis Claude Code est décrit correctement |
| 2 | Routage par tâche | Planification → modèle de raisonnement ; code → modèle code ; recherche de fichiers → petit modèle rapide | Règles configurables, testées |
| 3 | Modèle de secours | Erreur ou limite atteinte → requête rejouée sur le modèle suivant d'une liste | Aucune session bloquée en cas de 429/5xx |
| 4 | File d'attente du quota | File partagée avec priorités (agent principal avant sous-agents), respect du quota NVIDIA | 3 agents en parallèle sans erreur 429 |
| 5 | Filtre anti-secrets | Détection des clés API, jetons, mots de passe, contenus de `.env` avant envoi ; blocage ou masquage | Un faux secret de test n'atteint jamais le fournisseur |
| 6 | Cache des réponses | Requête identique récente servie depuis le disque | Plafond disque réglable |
| 7 | Compression du contexte | Longs résultats d'outils résumés avant envoi aux petits modèles | Moins d'erreurs « contexte trop long » |
| 8 | FreeLLMAPI | Ajouté comme fournisseur dans FCC | Requêtes routées et bascule testées |

## Phase 2 — Installation et configuration

Au lancement, une fenêtre « Assistant d'installation » liste tout ce qu'il faut installer, créer ou saisir. **Le bouton Continuer reste grisé tant que l'étape en cours n'est pas validée par un test réel.** Chaque étape : explication, bouton « Comment faire » (lien direct), champ de saisie si besoin, bouton « Vérifier », statut.

| # | Étape | Obligatoire | Vérification |
|---|---|---|---|
| 1 | Vérification du Mac (macOS, mémoire, disque, Internet) | Oui | Automatique |
| 2 | Outils : Python, `uv`, Node.js 20+, Git, FFmpeg, yt-dlp, Deno, Claude Code (installation après accord) | Oui | Chaque outil lancé, version lue |
| 3 | Clé API NVIDIA (build.nvidia.com) | Oui | Appel réel à un modèle texte ET un modèle vision |
| 4 | FreeLLMAPI : installation, clé de chiffrement générée, clé NVIDIA ajoutée | Oui | Le service démarre et répond |
| 5 | Clé Groq (transcription vidéo) | Recommandé | Appel de test |
| 6 | Clé Gemini (analyse vidéo, secours) | Recommandé | Appel de test |
| 7 | Autres fournisseurs gratuits | Non | Appel de test par clé |
| 8 | Profil (Équilibré / Économe / Qualité max) + dossier de projet | Oui | Dossier accessible |
| 9 | Test final : texte, image PNG, courte vidéo si 5 ou 6 faite | Oui | Les trois réponses arrivent |

- Étape « Recommandé » sautée → l'assistant dit ce qui ne marchera pas et la garde dans Réglages.
- Clés dans le **Trousseau macOS**. Reprise à la dernière étape validée si la fenêtre est fermée.
- Maquette validée : https://claude.ai/artifact/KvDTHcHU2bhVhPDygCqcVE
- Vérification hebdomadaire du catalogue NVIDIA (modèles retirés → remplacement proposé). Configuration exportable en un fichier.

## Phase 3 — Interface type Claude Desktop

Application Mac légère (**Tauri**, pas Electron) affichant une interface web servie par FCC+. Elle pilote Claude Code via l'Agent SDK (sortie en flux JSON) → on garde tous les outils de Claude Code sans les réécrire.

| Zone | Contenu |
|---|---|
| Barre latérale gauche | Projets, historique, « Nouvelle tâche » |
| Zone centrale | Conversation Markdown, code coloré + copier, aperçu des diffs, glisser-déposer images/fichiers |
| Barre de saisie | Texte, trombone, puce « modèle » (Auto par défaut), puce « agents » |
| Panneau droit (repliable) | Agents en cours : nom, tâche, modèle, statut, bouton stop ; jauge du quota |
| Réglages | Fournisseurs et clés, modèles par rôle, agents, filtre anti-secrets, thème clair/sombre |

Ergonomie : tout en français (« Modèle pour les images » plutôt que `MODEL_SONNET`) ; confirmation avant toute action dangereuse ; chaque erreur affiche sa cause et un bouton pour la corriger ; raccourcis ⌘N, ⌘K, ⌘. (arrêt des agents).

## Phase 4 — Agents, plugins, vidéo

### Équipe d'agents (fichiers `.claude/agents/*.md`)

| Agent | Rôle | Niveau |
|---|---|---|
| Chef de projet | Comprend la demande, découpe, répartit | opus → modèle de raisonnement |
| Architecte | Structure, fichiers à toucher | opus |
| Codeur | Écrit le code | sonnet → modèle code/vision |
| Testeur | Écrit et lance les tests | haiku → petit modèle rapide |
| Relecteur | Bugs et failles avant validation | opus |
| Analyste visuel | Captures, graphiques, maquettes | sonnet (VL) |

Parallélisme : tâches indépendantes dans des copies séparées (`git worktree`) ; relecture + tests ; fusion validée par l'utilisateur en un clic. Plafond automatique selon le quota (2 à 3 agents par défaut).

### Plugins
Onglet « Plugins » : catalogue des marketplaces officielle et communautaire, installation en un clic (`claude plugin install <nom>@claude-plugins-official`), activation par projet.

### Analyse de vidéos
Plugin **Watch** (https://github.com/bradautomates/claude-video, MIT) : images horodatées + transcription via yt-dlp (YouTube, Facebook, Instagram, TikTok, X…). Images → routage vision ; parole → sous-titres, sinon Groq ; option Gemini. Niveau « économe » par défaut. WhisperX local désactivé. Cookies Instagram/Facebook seulement depuis un compte secondaire, sur activation explicite.

### Studio vidéo (module séparé, désactivé par défaut)
Objectif : petits dessins animés narrés pour enfants, 7 à 8 min (~1 000 mots, ~100 scènes de 4-5 s), à partir d'une idée.

- **Aucune API payante.** Seedance exclu (propriétaire). Modèles open source uniquement.
- Moteur : **Wan 2.2 TI2V-5B** (Apache 2.0, usage commercial OK) via **ComfyUI**.
  - Par défaut : GPU gratuit **Kaggle** (~30 h/semaine), Colab gratuit en secours.
  - En local si le Mac est Apple Silicon avec 32 Go (ex. Mac Studio M1 Max) : génération lente mais autonome ; Kaggle en complément pour la vitesse et pour Wan 14B.
  - Option GPU loué : désactivée, plafond de dépenses obligatoire si activée.
- Orchestrateur : **Pixelle-Video** (https://github.com/AIDC-AI/Pixelle-Video, Apache 2.0). Alternative à tester : **OpenMontage** (AGPL, pilotable par Claude Code).
- Chaîne : histoire (LLM gratuit, découpage en scènes) → personnages (image de référence validée) → animation image-vers-vidéo → voix (TTS local, **voix française à licence commerciale** — attention, Siwis/Piper, XTTS v2, F5-TTS sont non commerciaux) → montage FFmpeg (calage sur la narration, musique libre de droits, sous-titres).
- Validation utilisateur : histoire, personnages, montage final.
- Économie de quota : 480p puis agrandissement, réutilisation des plans récurrents, enchaînement depuis la dernière image, répartition Kaggle/Colab/local.
- À vérifier : connexion de Pixelle-Video à un ComfyUI distant (seule l'adresse locale est documentée).
- Écartés : LTX Desktop, MoneyPrinterTurbo, Artcraft, SamurAIGPT/seedance-2-generator (interface vers API payante).

## Phase 5 — Finitions et sobriété

| Poste | Cible |
|---|---|
| Application Tauri | Installeur de quelques dizaines de Mo au plus |
| Mémoire au repos | < 200 Mo |
| Processeur au repos | ~0 % (pas de boucle d'interrogation) |
| Modèles locaux | Aucun chargé sans demande |
| Disque (cache, journaux) | Plafond réglable, 1 Go par défaut |
| Agents simultanés | 2 à 3 par défaut |

Plus : tableau de bord du quota, mises à jour en un clic, mesure réelle des cibles.

## Feuille de route

0. **Fondations** : fork FCC + FreeLLMAPI, installation, tests de départ.
1. **Moteur** (utile dès ici) : routage vision/tâche, secours, file du quota, anti-secrets, cache, FreeLLMAPI.
2. **Installation facile** : installeur, assistant 9 étapes, profils.
3. **Interface** : app Tauri type Claude Desktop.
4. **Agents, plugins, vidéo** : équipe d'agents, worktrees, onglet Plugins, Watch, Studio vidéo.
5. **Finitions** : mesures, tableau de bord, mises à jour.

## Limites et risques

| Risque | Parade |
|---|---|
| Modèles ouverts moins fiables que Claude sur les outils | Agent relecteur + tests ; vrai Claude pour le critique |
| Quota gratuit NVIDIA changeant | File d'attente, cache, secours FreeLLMAPI/Ollama |
| Catalogue NVIDIA mouvant | Vérification hebdomadaire |
| Code lu par un tiers | Filtre anti-secrets, pas de code confidentiel |
| Évolutions de FCC / Claude Code | Modifications isolées en modules, fork suivi |
| Ampleur du chantier | Phases livrables une par une |

À vérifier : conditions d'utilisation de Claude Code branché sur d'autres modèles.

## Démarrage

1. Installer FreeLLMAPI et y coller les clés gratuites (NVIDIA, Groq, Gemini…).
2. Forker FCC sous le nom `fcc-plus`, cloner, ouvrir dans Claude Code (le vrai Claude, abonnement Pro).
3. Placer ce fichier à la racine sous le nom `CLAUDE.md`.
4. Demande de départ : « Lis CLAUDE.md. Fais la phase 0, puis la phase 1 : FreeLLMAPI branché comme fournisseur, routage vision, modèle de secours, file d'attente du quota, filtre anti-secrets. Un module par fonction, des tests pour chacun, sans modifier le reste du code. »
5. Tester chaque phase avec la clé NVIDIA avant la suivante.
