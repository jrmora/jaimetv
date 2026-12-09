"""Tests de fumée de Docker Dev (étape 4 de la chaîne, composante ⑤).

Interrogent le conteneur lancé à partir de l'image, avec le catalogue d'essai
(chaine/docker/catalogue_essai.py), comme le ferait un utilisateur : le conteneur
démarre, les pages répondent, l'IA comprend une demande et propose des titres, et la
requête est journalisée pour le suivi (⑦). Bibliothèque standard seulement : le script
tourne sur le runner, hors de l'image.

Usage : python chaine/docker/tests_fumee.py --url http://127.0.0.1:5090 --conteneur pickfilm-dev
Code de sortie 1 si un test échoue ; résumé Markdown dans GITHUB_STEP_SUMMARY.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

CARTE = re.compile(r'<article class="catalog-card')


def obtenir(url, chemin, **parametres):
    adresse = url + chemin + ("?" + urllib.parse.urlencode(parametres) if parametres else "")
    debut = time.perf_counter()
    try:
        with urllib.request.urlopen(adresse, timeout=60) as reponse:
            corps = reponse.read().decode("utf-8")
            statut = reponse.status
    except urllib.error.HTTPError as erreur:
        corps, statut = erreur.read().decode("utf-8", "replace"), erreur.code
    return statut, corps, (time.perf_counter() - debut) * 1000


def docker(*arguments):
    return subprocess.run(["docker", *arguments], capture_output=True, text=True, check=False)


def page_ia(corps):
    return "<strong>Entendí:</strong>" in corps and 'class="alert alert-warning"' not in corps


def ia_semantique(corps):
    """Sans modèle, l'application se rabat sur les plus votés avec une note ⚠ : ce n'est pas l'IA."""
    return page_ia(corps) and "Orden: por parecido con lo que pediste" in corps and "⚠" not in corps


def tests(url, version=None):
    """(nom, chemin, paramètres, contrôle du corps, description du contrôle)"""
    def sante(corps):
        reponse = json.loads(corps)
        return reponse.get("status") == "ok" and (version is None or reponse.get("version") == version)

    return [
        ("Santé", "/health", {}, sante, "statut ok" + (f", version {version[:7]}" if version else "")),
        ("Catalogue des films", "/movies", {}, lambda corps: len(CARTE.findall(corps)) > 0, "au moins une fiche"),
        ("Page Pick film with AI", "/pick", {}, lambda corps: 'id="pick-prompt"' in corps, "champ de saisie présent"),
        ("IA : description libre", "/pick", {"q": "una película sobre viajes en el tiempo y el espacio"},
         lambda corps: ia_semantique(corps) and len(CARTE.findall(corps)) > 0,
         "tri par parecido (modèle utilisé), au moins une fiche, aucune note ⚠"),
        ("IA : genre et thème", "/pick", {"q": "comedias de navidad"},
         lambda corps: page_ia(corps) and "Género: comedia" in corps, "filtres compris (Género: comedia)"),
        ("Recherche par titre", "/pick", {"q": "Interstellar", "mode": "search"},
         lambda corps: "Interstellar" in corps and len(CARTE.findall(corps)) > 0, "fiche « Interstellar » trouvée"),
    ]


def requetes_journalisees(conteneur):
    commande = ("import sqlite3; print(sqlite3.connect('/donnees/catalog.db')"
                ".execute(\"SELECT COUNT(*) FROM pick_log WHERE mode='ai'\").fetchone()[0])")
    resultat = docker("exec", conteneur, "python", "-c", commande)
    return int(resultat.stdout.strip()) if resultat.returncode == 0 and resultat.stdout.strip().isdigit() else -1


def main(arguments=None):
    analyseur = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analyseur.add_argument("--url", default="http://127.0.0.1:5090")
    analyseur.add_argument("--conteneur", default="pickfilm-dev")
    analyseur.add_argument("--image", default="", help="Nom de l'image, pour le rapport")
    analyseur.add_argument("--version", help="Commit attendu dans la réponse de /health")
    options = analyseur.parse_args(arguments)

    lignes = []
    reussite = True
    for nom, chemin, parametres, controle, attendu in tests(options.url, options.version):
        statut, corps, duree = obtenir(options.url, chemin, **parametres)
        try:
            ok = statut == 200 and controle(corps)
        except ValueError:
            ok = False
        reussite &= ok
        requete = f"`{chemin}`" + (f" « {parametres['q']} »" if "q" in parametres else "")
        lignes.append(f"| {nom} | {requete} | {statut} | {duree:.0f} ms | {attendu} | {'✅' if ok else '❌'} |")

    journalisees = requetes_journalisees(options.conteneur)
    ok = journalisees >= 2
    reussite &= ok
    lignes.append(f"| Journal des requêtes (⑦) | table `pick_log` | — | — | 2 requêtes IA ou plus ({journalisees}) | "
                  f"{'✅' if ok else '❌'} |")

    journaux = docker("logs", options.conteneur).stdout + docker("logs", options.conteneur).stderr
    ok = "Traceback" not in journaux
    reussite &= ok
    lignes.append(f"| Journaux du conteneur | `docker logs` | — | — | aucune trace d'erreur | {'✅' if ok else '❌'} |")

    sante = docker("inspect", "-f", "{{.State.Health.Status}}", options.conteneur).stdout.strip()
    memoire = docker("stats", "--no-stream", "--format", "{{.MemUsage}}", options.conteneur).stdout.strip()
    taille = docker("image", "inspect", "-f", "{{.Size}}", options.image).stdout.strip() if options.image else ""

    rapport = [f"## Docker Dev — {'✅ tests de fumée réussis' if reussite else '❌ tests de fumée en échec'}", ""]
    if options.image:
        rapport.append(f"Image `{options.image}`" + (f" · {int(taille) / 1e6:.0f} Mo" if taille.isdigit() else ""))
    rapport += [f"État Docker : `{sante or 'inconnu'}` · mémoire : {memoire or 'inconnue'}", "",
                "| Test | Requête | HTTP | Durée | Attendu | Statut |", "|---|---|---|---|---|---|", *lignes, ""]
    if not reussite:
        rapport += ["<details><summary>Derniers journaux du conteneur</summary>", "", "```",
                    *journaux.splitlines()[-40:], "```", "</details>", ""]
    texte = "\n".join(rapport)
    print(texte)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as resume:
            resume.write(texte + "\n")
    return 0 if reussite else 1


if __name__ == "__main__":
    sys.exit(main())
