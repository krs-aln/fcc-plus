// Fenêtre Mac de FCC+ : une coquille légère autour de l'interface servie par
// « fccplus » (http://127.0.0.1:8090/app).
//
// Au lancement : si fccplus ne répond pas déjà, la fenêtre le démarre, affiche
// « Démarrage de FCC+… » puis charge l'interface. À la fermeture, elle arrête
// proprement le fccplus qu'elle a démarré (qui arrête FCC à son tour).
// La page web n'a aucune permission Tauri : elle ne peut rien faire sur le Mac
// en dehors de ce que le serveur FCC+ propose déjà.

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::env;
use std::fs::{self, OpenOptions};
use std::net::{SocketAddr, TcpStream};
use std::path::{Path, PathBuf};
use std::os::unix::process::CommandExt;
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::thread;
use std::time::{Duration, Instant};

use tauri::{Manager, RunEvent, Url};

const PORT: u16 = 8090;
const ATTENTE_MAX: Duration = Duration::from_secs(120);

struct ProcessusFccplus(Mutex<Option<Child>>);

fn accueil() -> PathBuf {
    env::var_os("HOME").map(PathBuf::from).unwrap_or_else(|| PathBuf::from("/"))
}

fn repond() -> bool {
    let adresse = SocketAddr::from(([127, 0, 0, 1], PORT));
    TcpStream::connect_timeout(&adresse, Duration::from_millis(300)).is_ok()
}

/// PATH du shell de l'utilisateur (une app lancée depuis le Dock n'en hérite pas).
fn path_utilisateur() -> String {
    let defaut = "/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin";
    let shell = env::var("SHELL").unwrap_or_else(|_| "/bin/zsh".into());
    let mut enfant = match Command::new(shell)
        .args(["-ilc", "printf '%s' \"$PATH\""])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
    {
        Ok(enfant) => enfant,
        Err(_) => return defaut.into(),
    };
    let debut = Instant::now();
    loop {
        match enfant.try_wait() {
            Ok(Some(_)) => break,
            Ok(None) if debut.elapsed() < Duration::from_secs(4) => thread::sleep(Duration::from_millis(50)),
            _ => {
                let _ = enfant.kill();
                return defaut.into();
            }
        }
    }
    let mut sortie = String::new();
    if let Some(mut flux) = enfant.stdout.take() {
        use std::io::Read;
        let _ = flux.read_to_string(&mut sortie);
    }
    let maison = accueil();
    let mut morceaux: Vec<String> = sortie.trim().split(':').filter(|p| !p.is_empty()).map(String::from).collect();
    for extra in [maison.join(".local/bin"), maison.join(".cargo/bin")] {
        let extra = extra.to_string_lossy().into_owned();
        if !morceaux.contains(&extra) {
            morceaux.push(extra);
        }
    }
    for extra in defaut.split(':') {
        if !morceaux.iter().any(|p| p == extra) {
            morceaux.push(extra.into());
        }
    }
    morceaux.join(":")
}

fn trouver(nom: &str, path: &str) -> Option<PathBuf> {
    path.split(':').map(|dossier| Path::new(dossier).join(nom)).find(|chemin| chemin.is_file())
}

/// La commande qui lance fccplus, d'après l'installation trouvée.
fn commande_fccplus(path: &str) -> Option<Command> {
    let maison = accueil();
    let projets = [
        env::var_os("FCCPLUS_DIR").map(PathBuf::from),
        Some(maison.join(".local/share/fccplus/fcc-plus")),
        Some(maison.join("FCC/fccplus")),
    ];
    let enveloppe = maison.join(".local/bin/fccplus");
    if env::var_os("FCCPLUS_DIR").is_none() && enveloppe.is_file() {
        let mut commande = Command::new(enveloppe);
        commande.arg("--sans-navigateur");
        return Some(commande);
    }
    let uv = trouver("uv", path)?;
    let projet = projets.into_iter().flatten().find(|p| p.join("pyproject.toml").is_file())?;
    let mut commande = Command::new(uv);
    commande.args(["run", "--project"]).arg(projet).args(["fccplus", "--sans-navigateur"]);
    Some(commande)
}

fn demarrer_fccplus() -> Result<Child, String> {
    let path = path_utilisateur();
    let mut commande = commande_fccplus(&path).ok_or_else(|| {
        "FCC+ n'est pas installé : lance d'abord le script d'installation (scripts/install-fccplus.sh).".to_string()
    })?;
    let journaux = accueil().join(".fcc/logs");
    let _ = fs::create_dir_all(&journaux);
    let journal = OpenOptions::new()
        .create(true)
        .append(true)
        .open(journaux.join("fccplus-app.log"))
        .map_err(|e| format!("Journal impossible à ouvrir : {e}"))?;
    let erreurs = journal.try_clone().map_err(|e| e.to_string())?;
    // Groupe de processus à part : à la fermeture, tout le groupe (uv, fccplus,
    // FCC) reçoit l'arrêt d'un coup, même si un intermédiaire ne le transmet pas.
    commande.process_group(0);
    commande
        .env("PATH", path)
        .stdin(Stdio::null())
        .stdout(journal)
        .stderr(erreurs)
        .spawn()
        .map_err(|e| format!("FCC+ ne démarre pas : {e}"))
}

fn afficher_erreur(fenetre: &tauri::WebviewWindow, message: &str) {
    let texte = message.replace('\\', "\\\\").replace('\'', "\\'");
    let _ = fenetre.eval(&format!(
        "document.querySelector('.rond')?.remove(); document.querySelector('p').textContent = '{texte}';"
    ));
}

fn arreter(etat: &ProcessusFccplus) {
    if let Some(mut enfant) = etat.0.lock().ok().and_then(|mut garde| garde.take()) {
        // Arrêt propre (SIGTERM) de tout le groupe : uv, fccplus et FCC.
        let groupe = format!("-{}", enfant.id());
        let _ = Command::new("kill").args(["-TERM", "--", &groupe]).status();
        let debut = Instant::now();
        while debut.elapsed() < Duration::from_secs(10) {
            if let Ok(Some(_)) = enfant.try_wait() {
                return;
            }
            thread::sleep(Duration::from_millis(100));
        }
        let _ = Command::new("kill").args(["-KILL", "--", &groupe]).status();
        let _ = enfant.wait();
    }
}

fn main() {
    let application = tauri::Builder::default()
        .manage(ProcessusFccplus(Mutex::new(None)))
        .setup(|app| {
            let fenetre = app.get_webview_window("principale").expect("fenêtre principale");
            let poignee = app.handle().clone();
            thread::spawn(move || {
                if !repond() {
                    match demarrer_fccplus() {
                        Ok(enfant) => {
                            if let Ok(mut garde) = poignee.state::<ProcessusFccplus>().0.lock() {
                                *garde = Some(enfant);
                            }
                        }
                        Err(message) => {
                            afficher_erreur(&fenetre, &message);
                            return;
                        }
                    }
                }
                let debut = Instant::now();
                while !repond() {
                    if debut.elapsed() > ATTENTE_MAX {
                        afficher_erreur(&fenetre, "FCC+ ne répond pas. Voir le journal ~/.fcc/logs/fccplus-app.log.");
                        return;
                    }
                    thread::sleep(Duration::from_millis(400));
                }
                let adresse = Url::parse(&format!("http://127.0.0.1:{PORT}/app")).expect("adresse valide");
                let _ = fenetre.navigate(adresse);
            });
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("construction de l'application FCC+");

    application.run(|poignee, evenement| {
        if let RunEvent::Exit = evenement {
            arreter(&poignee.state::<ProcessusFccplus>());
        }
    });
}
