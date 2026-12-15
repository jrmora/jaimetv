"""Prépare l'annotation experte du jeu d'évaluation (étape 2 de la chaîne).

Pour chaque requête sémantique, réunit jusqu'à 24 candidats issus de sources indépendantes
(*pooling*) : le modèle actuel, la recherche par mots-clés (BM25) et, pour « parecido a »,
les recommandations de TMDB. Les candidats sont mélangés : l'expert ne sait pas d'où ils
viennent. Écrit donnees/evaluation/candidats.json et la page d'annotation annotation.html.

Usage : python -m chaine.evaluation.generer_candidats [--sans-tmdb]
"""

import argparse
import dataclasses
import json
import random
import re
import sys
from pathlib import Path

import numpy as np

from chaine.evaluation.catalogue_fige import DONNEES, CatalogueFige, calculer_vecteurs, charger
from chaine.evaluation.recherche_mots_cles import RechercheMotsCles
from prompt_filters import reference_concepts
from recommender import Recommender, saga_names
from semantic import SemanticEncoder

DOSSIER = DONNEES / "evaluation"
MODELE_HTML = Path(__file__).with_name("annotation_modele.html")
PAR_SOURCE = {"modele": 12, "mots_cles": 12, "tmdb": 8}
MAXIMUM = 24


def filtres_de_base(catalogue, filtres):
    """Titres admissibles selon les filtres stricts, comme au début de Recommender.recommend."""
    return catalogue.latin & np.array([
        filtres.matches(entree["kind"], entree["genres"], entree["providers"], entree["year"], entree["runtime"],
                        watched=False, keywords=entree["keywords"], text=catalogue.texts[position])
        for position, entree in enumerate(catalogue.titles)], dtype=bool)


def admissibles_parecido(catalogue, position):
    """Titres semblables admissibles : genre commun avec la référence, hors référence et hors saga."""
    reference = catalogue.titles[position]
    genres = reference_concepts(reference["kind"], reference["genres"])
    saga = re.compile("|".join(r"(?<!\w)" + re.escape(nom) + r"(?!\w)" for nom in saga_names(catalogue.names[position])))
    return np.array([
        indice != position and (not genres or bool(genres & concepts)) and not any(saga.search(nom) for nom in noms)
        for indice, (noms, concepts) in enumerate(zip(catalogue.names, catalogue.concepts))], dtype=bool)


def synopsis(titre):
    """Synopsis seul : le texte indexé commence par le titre TMDB et les genres (voir catalog.semantic_text)."""
    prefixe = " ".join(part for part in (titre["titles"][0] if titre["titles"] else "", " ".join(titre["genres"])) if part)
    texte = titre["text"]
    return texte[len(prefixe):].strip() if texte.startswith(prefixe) else texte


def meilleurs(scores, masque, nombre):
    candidats = np.flatnonzero(masque & (scores > 0))
    return [int(position) for position in candidats[np.argsort(-scores[candidats], kind="stable")][:nombre]]


def main(arguments=None):
    analyseur = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analyseur.add_argument("--sans-tmdb", action="store_true", help="Ne pas interroger TMDB (recommandations)")
    analyseur.add_argument("--requetes", help="Identifiants séparés par des virgules (par défaut : toutes)")
    options = analyseur.parse_args(arguments)

    extrait = charger()
    titres = extrait["titres"]
    requetes = json.loads((DOSSIER / "requetes.json").read_text(encoding="utf-8"))
    encodeur = SemanticEncoder()
    vecteurs, modele = calculer_vecteurs(titres, encodeur)
    recommandeur = Recommender(CatalogueFige(titres, vecteurs, modele), encodeur)
    catalogue = recommandeur.snapshot()
    recherche = RechercheMotsCles(catalogue.titles)
    client = None
    if not options.sans_tmdb:
        from tmdb import TMDBClient
        client = TMDBClient()

    sortie = []
    choisies = set(options.requetes.split(",")) if options.requetes else None
    chemin_jugements = DOSSIER / "jugements.json"
    juges = json.loads(chemin_jugements.read_text(encoding="utf-8"))["jugements"] if chemin_jugements.exists() else {}
    for requete in requetes["semantiques"]:
        if choisies is not None and requete["id"] not in choisies:
            continue
        reponse = recommandeur.recommend(requete["requete"], 1)
        filtres = reponse["filters"]
        sources = {"modele": [catalogue.positions[(item["kind"], item["tmdb_id"])] for item in reponse["items"]]}
        masque = filtres_de_base(catalogue, filtres)
        if reponse["reference"]:
            position = catalogue.records[(reponse["reference"]["kind"], reponse["reference"]["record_id"])]
            masque &= admissibles_parecido(catalogue, position)
            sources["mots_cles"] = meilleurs(recherche.scores(recherche.mots_caracteristiques(position)), masque, 12)
            if client:
                reference = catalogue.titles[position]
                identifiants = client.recommendations(reference["kind"], reference["tmdb_id"])
                sources["tmdb"] = [catalogue.positions[(reference["kind"], identifiant)] for identifiant in identifiants
                                   if (reference["kind"], identifiant) in catalogue.positions
                                   and masque[catalogue.positions[(reference["kind"], identifiant)]]]
        elif filtres.kids or filtres.themes:
            # Source indépendante des filtres de thème et « para niños » : BM25 sur la requête entière, sans
            # ces filtres, pour que l'expert voie aussi les titres qu'ils écarteraient.
            large = filtres_de_base(catalogue, dataclasses.replace(filtres, kids=False, themes=[]))
            sources["mots_cles"] = meilleurs(recherche.scores(requete["requete"]), large, 12)
        else:
            sources["mots_cles"] = meilleurs(recherche.scores(filtres.query or requete["requete"]), masque, 12)

        reunis = {}
        for source, positions in sources.items():
            for position in positions[:PAR_SOURCE[source]]:
                reunis.setdefault(position, []).append(source)
        positions = list(reunis)[:MAXIMUM]
        # Les candidats déjà présentés à l'expert restent dans la page : ses décisions sont conservées.
        for kind, tmdb_id in juges.get(requete["id"], {}).get("candidats", []):
            position = catalogue.positions.get((kind, tmdb_id))
            if position is not None and position not in positions:
                positions.append(position)
                reunis[position] = ["deja_juge"]
        random.Random(requete["id"]).shuffle(positions)
        sortie.append({**requete, "compris": reponse["understood"], "candidats": [{
            "kind": catalogue.titles[position]["kind"], "tmdb_id": catalogue.titles[position]["tmdb_id"],
            "titre": catalogue.titles[position]["titles"][0], "titres": catalogue.titles[position]["titles"][1:],
            "annee": catalogue.titles[position]["year"], "genres": catalogue.titles[position]["genres"],
            "texte": synopsis(catalogue.titles[position]) or "(sans synopsis)", "sources": reunis[position],
        } for position in positions]})
        comptes = {source: len(positions) for source, positions in sources.items()}
        print(f"{requete['id']} {requete['requete']!r} : {len(positions)} candidats {comptes}")

    contenu = {"version": 1, "catalogue": extrait["empreinte"], "modele": modele, "requetes": sortie}
    (DOSSIER / "candidats.json").write_text(json.dumps(contenu, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    donnees = json.dumps(contenu, ensure_ascii=False).replace("</", "<\\/")
    page = MODELE_HTML.read_text(encoding="utf-8").replace("/*DONNEES*/null", donnees)
    (DOSSIER / "annotation.html").write_text(page, encoding="utf-8")
    total = sum(len(requete["candidats"]) for requete in sortie)
    print(f"{total} jugements à faire → {DOSSIER / 'annotation.html'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
