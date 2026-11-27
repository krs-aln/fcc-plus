#!/bin/sh
# Installe FCC+ en une commande (macOS) :
#
#   curl -fsSL https://raw.githubusercontent.com/krs-aln/fcc-plus/main/scripts/install-fccplus.sh | sh
#
# Ce script :
#   1. vérifie macOS, Git et uv (installe uv dans ~/.local/bin s'il manque) ;
#   2. télécharge FCC+ dans ~/.local/share/fccplus/fcc-plus (ou le met à jour) ;
#   3. installe ses dépendances Python (sur Mac Intel, compile OpenSSL dans
#      ~/.local/share/fccplus/openssl si nécessaire) ;
#   4. construit l'interface (si Node.js est présent) ;
#   5. crée la commande « fccplus » dans ~/.local/bin ;
#   6. lance « fccplus », qui ouvre l'assistant d'installation.
# L'application Mac (fenêtre Tauri) se construit à part :
#   cd fccplus-app && npm ci && npm run build   (Rust requis)
# Rien n'est installé dans les dossiers système ; aucun mot de passe demandé.
#
# Réglages possibles (variables d'environnement) :
#   FCCPLUS_REPO, FCCPLUS_BRANCH, FCCPLUS_DIR, FCCPLUS_BIN, FCCPLUS_NO_LAUNCH=1
set -eu

REPO=${FCCPLUS_REPO:-https://github.com/krs-aln/fcc-plus.git}
BRANCH=${FCCPLUS_BRANCH:-main}
HOME_PLUS="$HOME/.local/share/fccplus"
DIR=${FCCPLUS_DIR:-$HOME_PLUS/fcc-plus}
BIN=${FCCPLUS_BIN:-$HOME/.local/bin}
OPENSSL_VERSION=3.6.5

dire() { printf '\n\033[1m==> %s\033[0m\n' "$1"; }
echec() { printf '\n\033[31mErreur : %s\033[0m\n' "$1" >&2; exit 1; }

[ "$(uname -s)" = "Darwin" ] || echec "FCC+ est prévu pour macOS."

dire "Vérification de Git"
if ! command -v git >/dev/null 2>&1 || ! git --version >/dev/null 2>&1; then
  xcode-select --install >/dev/null 2>&1 || true
  echec "Git manque. Une fenêtre d'Apple vient de s'ouvrir : accepte l'installation des « outils de ligne de commande », puis relance cette commande."
fi

dire "Vérification de uv"
export PATH="$HOME/.local/bin:$PATH"
if ! command -v uv >/dev/null 2>&1; then
  curl -LsSf https://astral.sh/uv/install.sh | sh
  command -v uv >/dev/null 2>&1 || echec "uv n'a pas pu être installé."
fi

dire "Téléchargement de FCC+ dans $DIR"
if [ -d "$DIR/.git" ]; then
  git -C "$DIR" fetch --quiet origin "$BRANCH"
  git -C "$DIR" checkout --quiet "$BRANCH"
  git -C "$DIR" merge --quiet --ff-only "origin/$BRANCH" || echec "Mise à jour impossible : des fichiers ont été modifiés à la main dans $DIR."
else
  mkdir -p "$(dirname "$DIR")"
  git clone --quiet --branch "$BRANCH" "$REPO" "$DIR"
fi

construire_openssl() {
  dire "Mac Intel : compilation d'OpenSSL $OPENSSL_VERSION (une seule fois, ~10 min)"
  travail=$(mktemp -d)
  archive="openssl-$OPENSSL_VERSION.tar.gz"
  base="https://github.com/openssl/openssl/releases/download/openssl-$OPENSSL_VERSION"
  curl -fsSL -o "$travail/$archive" "$base/$archive"
  curl -fsSL -o "$travail/$archive.sha256" "$base/$archive.sha256"
  attendu=$(awk '{print $1}' "$travail/$archive.sha256")
  obtenu=$(shasum -a 256 "$travail/$archive" | awk '{print $1}')
  [ "$attendu" = "$obtenu" ] || echec "Le fichier OpenSSL téléchargé est corrompu."
  tar -xzf "$travail/$archive" -C "$travail"
  (
    cd "$travail/openssl-$OPENSSL_VERSION"
    ./Configure darwin64-x86_64-cc no-shared no-tests \
      --prefix="$HOME_PLUS/openssl" --openssldir="$HOME_PLUS/openssl/ssl" >/dev/null
    make -j"$(sysctl -n hw.ncpu)" >/dev/null
    make install_sw >/dev/null
  )
  rm -rf "$travail"
}

dire "Installation des dépendances Python"
if ! uv sync --locked --project "$DIR" --quiet; then
  [ "$(uname -m)" = "x86_64" ] || echec "Installation des dépendances impossible."
  [ -x "$HOME_PLUS/openssl/bin/openssl" ] || construire_openssl
  OPENSSL_DIR="$HOME_PLUS/openssl" OPENSSL_STATIC=1 \
    uv sync --locked --project "$DIR" --quiet || echec "Installation des dépendances impossible."
fi

dire "Construction de l'interface"
if command -v npm >/dev/null 2>&1; then
  (cd "$DIR/fccplus-ui" && npm ci --no-audit --no-fund --silent && npm run build --silent) \
    || echec "Construction de l'interface impossible."
else
  printf "Node.js manque : l'assistant d'installation te proposera de l'installer ;\nl'interface sera construite ensuite avec « cd %s/fccplus-ui && npm ci && npm run build ».\n" "$DIR"
fi

dire "Création de la commande fccplus"
mkdir -p "$BIN"
cat > "$BIN/fccplus" <<EOF
#!/bin/sh
exec uv run --project "$DIR" fccplus "\$@"
EOF
chmod +x "$BIN/fccplus"

case ":$PATH:" in
  *":$BIN:"*) ;;
  *) printf '\nAjoute %s à ton PATH (dans ~/.zshrc) :\n  export PATH="%s:$PATH"\n' "$BIN" "$BIN" ;;
esac

if [ "${FCCPLUS_NO_LAUNCH:-}" = "1" ]; then
  dire "FCC+ est installé. Lance « fccplus » pour ouvrir l'assistant."
  exit 0
fi
dire "Lancement de FCC+ : l'assistant d'installation va s'ouvrir dans ton navigateur"
exec "$BIN/fccplus"
