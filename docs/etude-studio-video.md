# Étude de faisabilité — Studio vidéo FCC+ (étape 4d)

> Version du 28/11/2026. À valider avant toute ligne de code.
> Objectif rappelé : un dessin animé narré pour enfants, de 7 à 8 minutes (environ 1 000 mots et 100 scènes de 4 à 5 secondes), à partir d'une idée, **sans aucune API payante**.

## En bref

| Question | Réponse | Confiance |
|---|---|---|
| Wan 2.2 (modèle d'animation) est-il utilisable ? | Oui : licence Apache 2.0, sans revendication de droits sur les vidéos produites | Sûre (fiche officielle) |
| Le GPU gratuit de Kaggle suffit-il ? | Techniquement, oui, mais de justesse : il faut compter **une semaine de quota pour un épisode** | Estimation, à mesurer |
| Kaggle autorise-t-il cet usage ? | **Pas pour un usage commercial** : ses conditions réservent le service à un usage « personnel et non commercial » | À confirmer (texte lu par un intermédiaire) |
| Colab gratuit en secours ? | Seulement en mode « carnet » : Google coupe les interfaces web (comme ComfyUI) sur l'offre gratuite | Sûre (FAQ Google) |
| Pixelle-Video peut-il piloter un ComfyUI distant ? | Oui, le réglage existe (`comfyui_url`), mais relier Kaggle ou Colab à l'extérieur demande un tunnel, mal vu par les deux | Sûre |
| Voix française à licence commerciale ? | **Oui, plusieurs**, dont une qui tourne sur le processeur du Mac | Sûre (fiches officielles) |
| Images des personnages et musique ? | FLUX.1 schnell (images) et ACE-Step (musique) : Apache 2.0 | Sûre |

**Conclusion :** le projet est faisable, mais **le choix de l'endroit où calculer dépend de l'usage des vidéos**.

**Décision du 28/11/2026 : en deux temps.**

1. **Phase d'essai, familiale** : épisodes pour tes enfants, calculés sur Kaggle (usage personnel, conforme). Ces épisodes ne seront **pas** republiés plus tard pour gagner de l'argent.
2. **Phase de publication** (YouTube avec revenus), seulement si l'essai est concluant : calcul **sur un Mac Apple Silicon de 32 Go ou plus**, ou sur un GPU loué avec un plafond de dépenses (option prévue par le cahier des charges, désactivée par défaut).

**Cible préférée : le calcul en local sur un Mac Apple Silicon** (achat d'occasion envisagé). Kaggle sert en attendant ce Mac, puis en complément pour les essais familiaux.

Le Studio est donc construit pour que **l'endroit du calcul soit interchangeable** (Kaggle, Mac local, GPU loué) sans rien changer au reste. Tous les modèles retenus ont déjà des licences qui permettent l'usage commercial.

## 1. Le calcul des animations

### Wan 2.2 TI2V-5B

- Licence Apache 2.0. La fiche officielle dit : « We claim no rights over your generated contents » (ils ne revendiquent aucun droit sur ce que tu génères).
- Il est conçu pour du 720p (1280×704). Le 480p n'est pas prévu officiellement pour ce modèle, mais il fonctionne dans ComfyUI selon des essais publiés. La qualité est à vérifier.
- Environ 10 Go de poids en version fp16, la seule utilisable sur les GPU de Kaggle (T4) et sur Mac.

### Temps de calcul estimé sur Kaggle (GPU T4)

Une mesure publiée sur une vraie machine Kaggle T4 donne **environ 9 secondes par étape** dans ComfyUI, pour un clip de 1 seconde en 720p (25 images, 20 étapes), soit environ 3 minutes.

Extrapolation pour une scène de 4 à 5 secondes :

| Résolution | Par scène | 100 scènes |
|---|---|---|
| 720p | 15 à 20 min | 25 à 35 h : **au-delà** du quota hebdomadaire (environ 30 h) |
| 480p | 6 à 9 min | 10 à 15 h, plus 2 à 3 h de chargements : **dans** le quota |
| 480p avec réutilisation des plans récurrents (−30 %) | — | 8 à 11 h |

Ce sont des estimations : le temps ne croît pas exactement avec le nombre d'images. **Il faut une vraie mesure** (voir « Prochaines étapes »). Des versions « accélérées » de Wan (4 à 8 étapes au lieu de 20) pourraient diviser ce temps par 3. Leur licence et leur qualité restent à vérifier.

### Sur un Mac Apple Silicon (rappel)

- **Mac Studio M2 Max 32 Go** : environ 20 à 40 minutes par scène, soit plusieurs nuits par épisode, en autonomie complète et sans aucune règle d'usage extérieure.
- **Mac mini M4 16 Go** : pas assez de mémoire pour Wan 2.2 en qualité normale.
- **Ton Mac actuel (Intel 2012)** : impossible.

## 2. Les règles d'usage (point le plus important)

### Kaggle

- Environ 30 h de GPU par semaine (cartes T4 ou P100), 12 h maximum par session. En période chargée, il peut y avoir une file d'attente.
- Le lancement peut se faire **sans ouvrir le site**, avec l'outil officiel en ligne de commande. FCC+ y envoie un carnet de travail, Kaggle le calcule en arrière-plan, puis FCC+ récupère les vidéos. Aucun tunnel n'est nécessaire.
- **Conditions d'utilisation**, selon le texte cité par un blog technique d'octobre 2026 (la page de Kaggle n'a pas pu être lue directement) :
  - le service est réservé à « your own internal, personal, non-commercial use » (ton usage personnel, non commercial) ;
  - la « server farming » (transformer Kaggle en serveur de calcul) est interdite ;
  - un abus peut mener à la suspension du compte.
- En pratique : produire des dessins animés **pour ta famille** sur Kaggle semble conforme. Les **publier pour gagner de l'argent** (YouTube monétisé, vente) ne l'est probablement pas.

### Colab gratuit

- La FAQ de Google indique que l'offre gratuite coupe les sessions qui utilisent une **interface web de génération de contenu**, ce qui est le cas de ComfyUI. Un calcul lancé depuis le carnet lui-même reste possible.
- Comme pour Kaggle, la question de l'usage commercial reste à vérifier.

### Conséquence pour Pixelle-Video

- Pixelle-Video (Apache 2.0) sait piloter un ComfyUI distant : réglages `comfyui.comfyui_url` et `comfyui.comfyui_api_key`.
- Mais un ComfyUI distant sur Kaggle ou Colab doit être joignable depuis ton Mac, donc par un tunnel. C'est précisément ce que les deux services surveillent.
- Sa voix par défaut est **Edge TTS**, qui utilise sans accord officiel un service de Microsoft. Elle est exclue par la règle « offres officielles seulement ».
- **Proposition** : n'utiliser Pixelle-Video qu'en **mode local** (ComfyUI sur un Mac Apple Silicon). Pour Kaggle, FCC+ enverrait lui-même des lots de scènes à calculer, sans tunnel.

## 3. La voix française

Le cahier des charges écartait Siwis/Piper comme « non commercial ». **C'est inexact** : la voix Siwis et ses données sont sous **CC BY 4.0**, donc utilisables commercialement **à condition de citer la source**.

| Modèle | Licence | Usage commercial | Français | Tourne sur le Mac ? |
|---|---|---|---|---|
| **Pocket TTS** (Kyutai, Paris), voix « estelle » | Modèle CC BY 4.0, voix CC0 | Oui, en citant Kyutai | Oui | **Oui, sur le processeur** (2 cœurs, environ 6 fois le temps réel sur un M4) |
| Qwen3-TTS (0,6 et 1,7 milliard de paramètres) | Apache 2.0 | Oui | Oui | Non : il lui faut une carte graphique (à faire tourner sur Kaggle) |
| Kokoro-82M, voix « ff_siwis » | Apache 2.0 (données CC BY 4.0) | Oui, en citant SIWIS | Oui, une seule voix, qualité moyenne | Probablement |
| Piper, voix « fr_FR-siwis » | CC BY 4.0 | Oui, en citant SIWIS | Oui | Oui, très léger |

Attention : certaines voix fournies avec Pocket TTS (dossiers `expresso` et `ears`) sont **non commerciales**. La voix « estelle » est en CC0, donc libre.

**Proposition** : Pocket TTS avec la voix « estelle » par défaut, calculée sur le Mac, sans GPU. Qwen3-TTS en option sur Kaggle pour varier les voix (une voix par personnage). Cloner une voix réelle reste exclu sans l'accord écrit de la personne.

## 4. Images des personnages et musique

| Besoin | Modèle | Licence | Remarque |
|---|---|---|---|
| Personnages et décors | **FLUX.1 schnell** | Apache 2.0, « personal, scientific, and commercial purposes » | 12 milliards de paramètres : à calculer sur Kaggle ou un Mac Apple Silicon |
| Variante | Qwen-Image | Apache 2.0 | 20 milliards de paramètres, plus lourd |
| Modifier un personnage en gardant son apparence | À choisir | — | **FLUX.1 Kontext [dev] est non commercial : exclu.** Piste : la version « Edit » de Qwen-Image (licence à vérifier) |
| Musique de fond | **ACE-Step** (3,5 milliards de paramètres) | Apache 2.0 | Produit 4 minutes de musique en quelques minutes sur GPU. Sinon, des morceaux CC0 |

## 5. Chaîne proposée

1. **Histoire** : un modèle gratuit, via FCC+, écrit l'histoire et la découpe en 100 scènes. → Tu valides le texte.
2. **Personnages** : FLUX.1 schnell crée une image de référence par personnage. → Tu valides les personnages.
3. **Animation** : Wan 2.2, de l'image vers la vidéo. Chaque scène part de la dernière image de la précédente quand c'est la même séquence. Les plans récurrents sont réutilisés.
4. **Voix** : Pocket TTS sur le Mac. La durée de chaque scène se cale sur la narration.
5. **Musique** : ACE-Step, ou des morceaux CC0.
6. **Montage** : FFmpeg sur le Mac (assemblage, sous-titres, mise à l'échelle depuis le 480p, générique avec les mentions de licence). → Tu valides le montage final.

Où se calcule l'étape 3, selon ta décision :
- **Usage familial** : Kaggle, par lots envoyés par FCC+ (environ un épisode par semaine).
- **Usage commercial** : sur un Mac Apple Silicon, en local (plusieurs nuits par épisode). Kaggle et Colab sont écartés tant que leurs conditions ne sont pas confirmées.
- **GPU loué** : désactivé, conformément au cahier des charges.

## Quel Mac chercher pour la vidéo en local

Ce qui compte, dans l'ordre : **la mémoire (32 Go minimum)**, puis **le nombre de cœurs graphiques** (puces « Max » de préférence), puis **un stockage de 1 To** (sinon un SSD externe). Les temps ci-dessous sont des estimations pour une scène de 4 à 5 secondes en 480p, à confirmer par une mesure.

| Mac (occasion) | Verdict | Temps par scène (estimation) |
|---|---|---|
| Mac Studio M1 Max ou M2 Max, 32 Go ou plus | **Très bon choix** | 20 à 40 min |
| MacBook Pro 14"/16" M1/M2/M3 Max, 32 Go ou plus | Très bon, mais chauffe sur les longs calculs | 20 à 40 min |
| Mac mini M4 Pro, 48 ou 64 Go | Bon | 30 à 50 min |
| Puces « Pro » M1/M2 avec 32 Go | Possible, plus lent | 40 à 70 min |
| Toute puce de base (M1 à M4) ou moins de 32 Go | **À éviter** pour la vidéo | — |

Pour un épisode de 100 scènes, compte donc **deux à trois jours de calcul** sur un bon Mac, moins si les plans récurrents sont réutilisés. Le même Mac fera tourner tout FCC+, bien plus vite que le Mac actuel.

## Décisions à prendre

1. ~~Usage des dessins animés~~ → **essai familial sur Kaggle, puis publication si concluant** (décidé le 28/11/2026).
2. **Achat d'un Mac Apple Silicon** : indispensable pour un usage commercial, ou pour ne dépendre de personne. Il faut au moins 32 Go de mémoire.
3. **Compte Kaggle** : il faut un compte avec numéro de téléphone vérifié pour avoir le GPU, et une clé d'accès (rangée dans le Trousseau).

## Points à connaître avant de publier sur YouTube (phase 2)

À vérifier sur les pages officielles de YouTube au moment de publier :

- **Contenu « conçu pour les enfants »** : il doit être déclaré comme tel. Les commentaires sont alors désactivés et les publicités ne sont pas personnalisées, ce qui rapporte nettement moins par vue.
- **Contenu généré par IA** : YouTube demande de signaler les contenus réalistes modifiés ou générés. Les vidéos répétitives ou produites en masse peuvent être exclues de la monétisation. Il faut des histoires originales et soignées, pas une production à la chaîne.
- **Mentions** : citer Kyutai (voix) et les autres licences CC BY dans la description ou le générique.

## Prochaines étapes proposées (après validation)

1. **Mesure réelle sur Kaggle** : un carnet qui calcule 3 scènes en 480p et en 720p, pour connaître le vrai temps par scène.
2. **Essai de voix sur ton Mac** : Pocket TTS lit une page d'histoire avec la voix « estelle », tu écoutes.
3. Selon les résultats : construction du module Studio vidéo, désactivé par défaut, en commençant par les étapes 1, 2, 4 et 6, qui ne demandent pas de GPU.

## Sources

- Wan 2.2 TI2V-5B : https://huggingface.co/Wan-AI/Wan2.2-TI2V-5B
- Mesure de Wan 2.2 sur Kaggle T4 : https://github.com/unslothai/unsloth/pull/12531
- Outil Kaggle en ligne de commande : https://github.com/Kaggle/kaggle-cli/blob/main/docs/kernels.md
- Lecture des conditions de Kaggle (source secondaire) : https://www.maborak.com/blog/kaggle-free-gpu-ai-server ; pages officielles à relire : https://www.kaggle.com/terms et https://www.kaggle.com/aup
- FAQ de Colab : https://research.google.com/colaboratory/faq.html
- Pixelle-Video : https://github.com/AIDC-AI/Pixelle-Video et `config.example.yaml`
- Pocket TTS : https://huggingface.co/kyutai/pocket-tts ; licences des voix : https://huggingface.co/kyutai/tts-voices
- Qwen3-TTS : https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice
- Kokoro : https://huggingface.co/hexgrad/Kokoro-82M
- Piper Siwis : https://huggingface.co/rhasspy/piper-voices/blob/main/fr/fr_FR/siwis/medium/MODEL_CARD
- FLUX.1 schnell : https://huggingface.co/black-forest-labs/FLUX.1-schnell
- Qwen-Image : https://huggingface.co/Qwen/Qwen-Image
- ACE-Step : https://huggingface.co/ACE-Step/ACE-Step-v1-3.5B
