"""Évalue le recommandeur de Pick film with AI, journalise l'exécution dans MLflow et applique
la barrière de qualité (étape 3 de la chaîne, composante ④).

Données (versionnées avec DVC) : donnees/reference/catalogue.json.gz,
donnees/evaluation/requetes.json et jugements.json. Référence : chaine/evaluation/reference.json.

Usage : python -m chaine.evaluation.evaluer [--suivi URI] [--barriere] [--rapport rapport.md]
Code de sortie 1 si --barriere est demandée et que la qualité baisse.
"""

import argparse
import hashlib
import json
import os
import platform
import resource
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

import recommender
import semantic
from chaine.evaluation import metriques
from chaine.evaluation.catalogue_fige import DONNEES, RACINE, CatalogueFige, calculer_vecteurs, charger
from chaine.evaluation.generer_candidats import admissibles_parecido, filtres_de_base, meilleurs
from chaine.evaluation.recherche_mots_cles import RechercheMotsCles
from prompt_filters import PromptFilters, parse_prompt

K = 10
EXPERIENCE = "pickfilm-recommandeur"
REFERENCE = Path(__file__).with_name("reference.json")
SUIVI_LOCAL = f"sqlite:///{DONNEES / 'mlflow' / 'mlflow.db'}"
CHAMPS_ATTENDUS = ("kinds", "genres", "excluded_genres", "themes", "providers", "year_min", "year_max",
                   "runtime_min", "runtime_max", "unseen", "kids", "setting")
NOMS = {"ndcg_10": "NDCG@10", "precision_10": "Précision@10", "mrr": "MRR", "rappel_20": "Rappel@20",
        "couverture_jugee_10": "Couverture jugée@10", "comprehension": "Compréhension (structurées)",
        "respect_filtres": "Respect des filtres (structurées)"}


def filtres_attendus(attendu):
    valeurs = {champ: attendu[champ] for champ in CHAMPS_ATTENDUS if champ in attendu}
    if "kinds" in valeurs:
        valeurs["kinds"] = tuple(valeurs["kinds"])
    return PromptFilters(**valeurs)


def ecarts_comprehension(filtres, attendu):
    """Champs interprétés autrement que prévu ; les champs absents valent leur valeur par défaut."""
    defaut = PromptFilters()
    ecarts = {}
    for champ in CHAMPS_ATTENDUS:
        obtenu = getattr(filtres, champ)
        voulu = attendu.get(champ, getattr(defaut, champ))
        if champ == "kinds":
            obtenu, voulu = sorted(obtenu), sorted(voulu)
        elif isinstance(voulu, list):
            obtenu, voulu = sorted(obtenu), sorted(voulu)
        if obtenu != voulu:
            ecarts[champ] = {"attendu": voulu, "obtenu": obtenu}
    return ecarts


def classement_mots_cles(catalogue, recherche, reponse, requete, nombre):
    """Référence simple (*baseline*) : BM25 avec les mêmes filtres stricts que le recommandeur."""
    masque = filtres_de_base(catalogue, reponse["filters"])
    if reponse["reference"]:
        position = catalogue.records[(reponse["reference"]["kind"], reponse["reference"]["record_id"])]
        masque &= admissibles_parecido(catalogue, position)
        scores = recherche.scores(recherche.mots_caracteristiques(position))
    else:
        scores = recherche.scores(reponse["filters"].query or requete)
    return [(catalogue.titles[p]["kind"], catalogue.titles[p]["tmdb_id"]) for p in meilleurs(scores, masque, nombre)]


def mesurer(classement, pertinents, juges):
    return {
        "ndcg_10": metriques.ndcg(classement, pertinents, K),
        "precision_10": metriques.precision(classement, pertinents, K),
        "mrr": metriques.rang_reciproque(classement, pertinents),
        "rappel_20": metriques.rappel(classement, pertinents, 2 * K),
        "couverture_jugee_10": metriques.couverture_jugee(classement, juges, K),
    }


def moyenne(lignes, cle):
    return float(np.mean([ligne[cle] for ligne in lignes])) if lignes else 0.0


def empreinte_fichier(chemin):
    return hashlib.sha256(chemin.read_bytes()).hexdigest()


def version_du_code():
    commit = os.environ.get("GITHUB_SHA")
    branche = os.environ.get("GITHUB_HEAD_REF") or os.environ.get("GITHUB_REF_NAME")
    try:
        commit = commit or subprocess.run(["git", "rev-parse", "HEAD"], cwd=RACINE, capture_output=True,
                                          text=True, check=True).stdout.strip()
        branche = branche or subprocess.run(["git", "branch", "--show-current"], cwd=RACINE, capture_output=True,
                                            text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        pass
    return commit or "inconnu", branche or "inconnue"


def memoire_maximale_mio():
    pic = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return pic / (1024 * 1024) if sys.platform == "darwin" else pic / 1024


def evaluer(journal=print):
    extrait = charger()
    titres = extrait["titres"]
    requetes = json.loads((DONNEES / "evaluation" / "requetes.json").read_text(encoding="utf-8"))
    chemin_jugements = DONNEES / "evaluation" / "jugements.json"
    jugements = json.loads(chemin_jugements.read_text(encoding="utf-8"))["jugements"]
    encodeur = semantic.SemanticEncoder()
    if not encodeur.downloaded():
        journal("Téléchargement du modèle…")
        encodeur.download()
    debut = time.perf_counter()
    vecteurs, modele = calculer_vecteurs(titres, encodeur, journal=journal)
    duree_vecteurs = time.perf_counter() - debut
    recommandeur = recommender.Recommender(CatalogueFige(titres, vecteurs, modele), encodeur)
    catalogue = recommandeur.snapshot()
    recherche = RechercheMotsCles(catalogue.titles)
    # Échauffement : la première requête charge le modèle ONNX ; elle n'entre pas dans les latences.
    recommandeur.recommend("una película para el fin de semana", 1)
    latences = []

    def recommander(requete):
        debut = time.perf_counter()
        reponse = recommandeur.recommend(requete, 1)
        latences.append((time.perf_counter() - debut) * 1000)
        return reponse

    semantiques = []
    for requete in requetes["semantiques"]:
        jugement = jugements[requete["id"]]
        pertinents = {tuple(titre) for titre in jugement["pertinents"]}
        juges = {tuple(titre) for titre in jugement["candidats"]}
        reponse = recommander(requete["requete"])
        classement = [(item["kind"], item["tmdb_id"]) for item in reponse["items"]]
        reference = classement_mots_cles(catalogue, recherche, reponse, requete["requete"], 2 * K)
        semantiques.append({**requete, "pertinents": len(pertinents), "classement": [list(t) for t in classement[:K]],
                            "modele": mesurer(classement, pertinents, juges),
                            "mots_cles": mesurer(reference, pertinents, juges)})

    structurees = []
    for requete in requetes["structurees"]:
        filtres = parse_prompt(requete["requete"], catalogue.platforms)
        ecarts = ecarts_comprehension(filtres, requete["attendu"])
        reponse = recommander(requete["requete"])
        attendus = filtres_attendus(requete["attendu"])
        respectes = [attendus.matches(entree["kind"], entree["genres"], entree["providers"], entree["year"],
                                      entree["runtime"], keywords=entree["keywords"],
                                      text=catalogue.texts[catalogue.positions[(entree["kind"], entree["tmdb_id"])]])
                     for item in reponse["items"]
                     for entree in [catalogue.titles[catalogue.positions[(item["kind"], item["tmdb_id"])]]]]
        structurees.append({**requete, "ecarts": ecarts, "resultats": len(respectes),
                            "respect": sum(respectes) / len(respectes) if respectes else 1.0})

    resultats = {
        **agreger(semantiques, structurees),
        "categories": {categorie: moyenne([l["modele"] for l in semantiques if l["categorie"] == categorie], "ndcg_10")
                       for categorie in sorted({l["categorie"] for l in semantiques})},
        "performance": {"latence_moyenne_ms": float(np.mean(latences)),
                        "latence_p95_ms": metriques.centile(latences, 95),
                        "duree_vecteurs_s": duree_vecteurs, "memoire_max_mio": memoire_maximale_mio()},
    }
    contexte = {
        "modele": modele, "architecture": encodeur.architecture, "revision": semantic.REVISION,
        "fichier_modele": encodeur.files()[0][0], "empreinte_modele": encodeur.files()[0][1],
        "poids_genres": recommender.GENRE_WEIGHT, "poids_popularite": recommender.POPULARITY_WEIGHT,
        "poids_mots_cles": recommender.KEYWORD_WEIGHT, "limite_similaires": recommender.SIMILAR_LIMIT,
        "catalogue": extrait["empreinte"], "titres": len(titres), "jugements": empreinte_fichier(chemin_jugements),
        "requetes_semantiques": len(semantiques), "requetes_structurees": len(structurees), "k": K,
    }
    return resultats, contexte, {"semantiques": semantiques, "structurees": structurees}


def agreger(semantiques, structurees):
    """Moyennes du modèle et de BM25 (requêtes sémantiques) et compréhension (requêtes structurées)."""
    lignes_modele = [ligne["modele"] for ligne in semantiques]
    lignes_mots_cles = [ligne["mots_cles"] for ligne in semantiques]
    return {
        "modele": {cle: moyenne(lignes_modele, cle) for cle in lignes_modele[0]},
        "mots_cles": {cle: moyenne(lignes_mots_cles, cle) for cle in lignes_mots_cles[0]},
        "structurees": {"comprehension": sum(not l["ecarts"] for l in structurees) / len(structurees),
                        "respect_filtres": float(np.mean([l["respect"] for l in structurees]))},
    }


def comparables(details, reference):
    """Moyennes sur les seules requêtes de la référence, et identifiants des nouvelles requêtes.

    Ajouter une requête difficile au jeu d'évaluation fait baisser la moyenne sans que le modèle
    ait régressé : la barrière compare donc des moyennes sur le même ensemble de requêtes. Les
    nouvelles requêtes comptent dès que la référence est mise à jour avec elles."""
    connues = reference.get("requetes")
    if connues is None:
        return agreger(details["semantiques"], details["structurees"]), []
    semantiques = [l for l in details["semantiques"] if l["id"] in connues["semantiques"]]
    structurees = [l for l in details["structurees"] if l["id"] in connues["structurees"]]
    nouvelles = [l["id"] for l in details["semantiques"] + details["structurees"]
                 if l["id"] not in connues["semantiques"] + connues["structurees"]]
    return agreger(semantiques, structurees), nouvelles


def appliquer_barriere(resultats, reference):
    """Contrôles de la barrière de qualité : (nom, valeur, seuil, réussi)."""
    valeurs = {**resultats["modele"], **resultats["structurees"]}
    controles = [(NOMS[cle], valeurs[cle], seuil - reference["tolerance"], valeurs[cle] >= seuil - reference["tolerance"])
                 for cle, seuil in reference["metriques"].items()]
    bm25 = resultats["mots_cles"]["ndcg_10"]
    controles.append(("NDCG@10 supérieur à BM25", resultats["modele"]["ndcg_10"], bm25, resultats["modele"]["ndcg_10"] > bm25))
    return controles


def rediger_rapport(resultats, contexte, details, controles, reference, identifiant_mlflow, commit, branche,
                    nouvelles=()):
    modele, bm25 = resultats["modele"], resultats["mots_cles"]
    reussite = all(controle[3] for controle in controles)
    lignes = [
        f"## Évaluation du modèle — {'✅ barrière franchie' if reussite else '❌ barrière non franchie'}",
        "",
        f"Commit `{commit[:7]}` (branche `{branche}`) · modèle `{contexte['fichier_modele']}` "
        f"({contexte['architecture']}) · {contexte['titres']} titres · {contexte['requetes_semantiques']} requêtes "
        f"sémantiques et {contexte['requetes_structurees']} structurées · exécution MLflow `{identifiant_mlflow}`",
        "",
        "| Métrique | Modèle | BM25 (*baseline*) | Référence | Écart |",
        "|---|---|---|---|---|",
    ]
    for cle in ("ndcg_10", "precision_10", "mrr", "rappel_20", "couverture_jugee_10"):
        ref = reference["metriques"].get(cle)
        ecart = f"{modele[cle] - ref:+.3f}" if ref is not None else "—"
        lignes.append(f"| {NOMS[cle]} | {modele[cle]:.3f} | {bm25[cle]:.3f} | {f'{ref:.3f}' if ref is not None else '—'} | {ecart} |")
    for cle in ("comprehension", "respect_filtres"):
        ref = reference["metriques"].get(cle)
        valeur = resultats["structurees"][cle]
        lignes.append(f"| {NOMS[cle]} | {valeur:.3f} | — | {f'{ref:.3f}' if ref is not None else '—'} | "
                      f"{f'{valeur - ref:+.3f}' if ref is not None else '—'} |")
    perf = resultats["performance"]
    lignes += [
        "",
        "NDCG@10 par catégorie : " + " · ".join(f"{c} {v:.3f}" for c, v in resultats["categories"].items()),
        "",
        f"Performance : latence moyenne {perf['latence_moyenne_ms']:.0f} ms, p95 {perf['latence_p95_ms']:.0f} ms, "
        f"mémoire maximale {perf['memoire_max_mio']:.0f} Mio.",
        "",
        f"### Barrière de qualité (tolérance {reference['tolerance']})",
        "",
        *([f"Calculée sur les requêtes de la référence ; nouvelles requêtes, non comptées tant que la référence "
           f"n'est pas mise à jour : {', '.join(f'`{i}`' for i in nouvelles)}.", ""] if nouvelles else []),
        "| Contrôle | Valeur | Seuil | Statut |",
        "|---|---|---|---|",
        *[f"| {nom} | {valeur:.3f} | {seuil:.3f} | {'✅' if ok else '❌'} |" for nom, valeur, seuil, ok in controles],
    ]
    pires = sorted(details["semantiques"], key=lambda ligne: ligne["modele"]["ndcg_10"])[:3]
    lignes += ["", "Requêtes les plus faibles : " + " · ".join(
        f"`{l['id']}` « {l['requete']} » ({l['modele']['ndcg_10']:.2f})" for l in pires)]
    mal_comprises = [l for l in details["structurees"] if l["ecarts"]]
    if mal_comprises:
        lignes += ["", "Requêtes structurées mal comprises : " + " · ".join(
            f"`{l['id']}` ({', '.join(l['ecarts'])})" for l in mal_comprises)]
    return "\n".join(lignes) + "\n", reussite


def journaliser(suivi, resultats, contexte, details, rapport, reussite, commit, branche):
    import mlflow

    mlflow.set_tracking_uri(suivi)
    if mlflow.get_experiment_by_name(EXPERIENCE) is None:
        mlflow.create_experiment(EXPERIENCE, artifact_location=os.environ.get("PICKFILM_ARTEFACTS_MLFLOW") or None)
    mlflow.set_experiment(EXPERIENCE)
    with mlflow.start_run(run_name=f"{branche}@{commit[:7]}") as execution:
        mlflow.set_tags({"branche": branche, "commit": commit, "barriere": "franchie" if reussite else "échouée",
                         "evenement": os.environ.get("GITHUB_EVENT_NAME", "local"),
                         "machine": f"{platform.system()} {platform.machine()}"})
        mlflow.log_params(contexte)
        mlflow.log_metrics({cle: valeur for cle, valeur in resultats["modele"].items()})
        mlflow.log_metrics({f"bm25_{cle}": valeur for cle, valeur in resultats["mots_cles"].items()})
        mlflow.log_metrics({f"ndcg_10_{cle}": valeur for cle, valeur in resultats["categories"].items()})
        mlflow.log_metrics({**resultats["structurees"], **resultats["performance"]})
        mlflow.log_dict(details, "resultats.json")
        mlflow.log_dict({cle: contexte[cle] for cle in ("modele", "revision", "fichier_modele", "empreinte_modele",
                                                        "architecture")}, "modele.json")
        mlflow.log_text(rapport, "rapport.md")
        return execution.info.run_id


def main(arguments=None):
    analyseur = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analyseur.add_argument("--suivi", default=os.environ.get("MLFLOW_TRACKING_URI", SUIVI_LOCAL),
                           help="URI de suivi MLflow (par défaut : base SQLite locale)")
    analyseur.add_argument("--sans-mlflow", action="store_true", help="Ne pas journaliser l'exécution")
    analyseur.add_argument("--barriere", action="store_true", help="Échouer si la qualité baisse")
    analyseur.add_argument("--rapport", type=Path, help="Écrire le rapport Markdown dans ce fichier")
    analyseur.add_argument("--resultats", type=Path, help="Écrire les métriques en JSON dans ce fichier")
    options = analyseur.parse_args(arguments)

    if options.suivi.startswith("sqlite:///"):
        Path(options.suivi.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    reference = json.loads(REFERENCE.read_text(encoding="utf-8"))
    resultats, contexte, details = evaluer()
    commit, branche = version_du_code()
    communs, nouvelles = comparables(details, reference)
    controles = appliquer_barriere(communs, reference)
    rapport, reussite = rediger_rapport(resultats, contexte, details, controles, reference, "—", commit, branche,
                                        nouvelles)
    if not options.sans_mlflow:
        identifiant = journaliser(options.suivi, resultats, contexte, details, rapport, reussite, commit, branche)
        rapport, _ = rediger_rapport(resultats, contexte, details, controles, reference, identifiant, commit, branche,
                                     nouvelles)
    print(rapport)
    if options.rapport:
        options.rapport.write_text(rapport, encoding="utf-8")
    if options.resultats:
        options.resultats.write_text(json.dumps(resultats, indent=2) + "\n", encoding="utf-8")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as resume:
            resume.write(rapport)
    return 1 if options.barriere and not reussite else 0


if __name__ == "__main__":
    sys.exit(main())
