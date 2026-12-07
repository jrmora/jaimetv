import gzip
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from chaine.evaluation.catalogue_fige import CatalogueFige, calculer_vecteurs, charger, enregistrer, extraire
from chaine.evaluation.recherche_mots_cles import RechercheMotsCles
from recommender import Recommender


def titre(kind, tmdb_id, nom, texte, genres=("Comedia",), votes=100):
    return {"kind": kind, "tmdb_id": tmdb_id, "text": texte, "overview": True, "latin": True, "titles": [nom],
            "genres": list(genres), "keywords": [], "providers": ["Netflix"], "year": 2000, "runtime": 100,
            "votes": votes, "record_ids": ["987654"]}


class MagasinFactice:
    def semantic_titles(self):
        return {("movies", 1): titre("movies", 1, "Navidad en casa", "Una comedia de navidad en familia."),
                ("series", 2): titre("series", 2, "Robo total", "Un robo perfecto en un banco.", ("Crimen",))}


class EncodeurFactice:
    model_id = "modele-factice"

    def __init__(self):
        self.appels = 0

    def unavailable_reason(self):
        return None

    def encode(self, texte):
        self.appels += 1
        vecteur = np.zeros(384, dtype=np.float32)
        vecteur[0 if any(mot in texte.lower() for mot in ("navidad", "regalos")) else 1] = 1
        return vecteur


class CatalogueFigeTests(unittest.TestCase):
    def setUp(self):
        self.dossier = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.dossier))

    def test_extract_keeps_only_tmdb_data_and_detects_changes(self):
        extrait = extraire(MagasinFactice())
        self.assertEqual([t["record_ids"] for t in extrait["titres"]], [["movies-1"], ["series-2"]])
        chemin = self.dossier / "catalogue.json.gz"
        enregistrer(extrait, chemin)
        premier = chemin.read_bytes()
        enregistrer(extrait, chemin)
        self.assertEqual(chemin.read_bytes(), premier, "same content, same file (stable DVC hash)")
        self.assertEqual(charger(chemin)["titres"], extrait["titres"])
        extrait["titres"][0]["votes"] = 1
        with gzip.open(chemin, "wt", encoding="utf-8") as fichier:
            json.dump(extrait, fichier)
        with self.assertRaises(ValueError):
            charger(chemin)

    def test_recommender_runs_on_the_frozen_catalog_with_cached_vectors(self):
        titres = extraire(MagasinFactice())["titres"]
        encodeur = EncodeurFactice()
        vecteurs, modele = calculer_vecteurs(titres, encodeur, self.dossier, journal=lambda message: None)
        calculer_vecteurs(titres, encodeur, self.dossier, journal=lambda message: None)
        self.assertEqual(encodeur.appels, 2, "second call reads the cache")
        recommandeur = Recommender(CatalogueFige(titres, vecteurs, modele), encodeur)
        reponse = recommandeur.recommend("una historia con regalos y nieve")
        self.assertEqual(reponse["order"], "similar")
        self.assertEqual(reponse["items"][0]["tmdb_id"], 1)


class RechercheMotsClesTests(unittest.TestCase):
    def test_bm25_ranks_the_matching_synopsis_first_and_ignores_stop_words(self):
        titres = list(MagasinFactice().semantic_titles().values())
        recherche = RechercheMotsCles(titres)
        scores = recherche.scores("una película sobre un robo")
        self.assertGreater(scores[1], 0)
        self.assertEqual(scores[0], 0)
        self.assertIn("robo", recherche.mots_caracteristiques(1))


if __name__ == "__main__":
    unittest.main()
