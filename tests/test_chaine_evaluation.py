import gzip
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from chaine.docker import catalogue_essai, tests_fumee
from chaine.evaluation import evaluer, metriques
from chaine.evaluation.catalogue_fige import CatalogueFige, calculer_vecteurs, charger, enregistrer, extraire
from chaine.evaluation.recherche_mots_cles import RechercheMotsCles
from prompt_filters import PromptFilters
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


class MetriquesTests(unittest.TestCase):
    def test_ranking_metrics_reward_relevant_titles_at_the_top(self):
        pertinents = {"a", "b"}
        self.assertAlmostEqual(metriques.ndcg(["a", "b", "x"], pertinents, 3), 1.0)
        self.assertLess(metriques.ndcg(["x", "a", "b"], pertinents, 3), 1.0)
        self.assertEqual(metriques.ndcg(["x", "y"], pertinents, 2), 0.0)
        self.assertAlmostEqual(metriques.precision(["x", "a", "b", "y"], pertinents, 4), 0.5)
        self.assertAlmostEqual(metriques.rappel(["x", "a"], pertinents, 2), 0.5)
        self.assertEqual(metriques.rappel(["a"], set(), 1), 0.0)
        self.assertAlmostEqual(metriques.rang_reciproque(["x", "y", "b"], pertinents), 1 / 3)
        self.assertEqual(metriques.rang_reciproque(["x"], pertinents), 0.0)

    def test_judged_coverage_and_percentile(self):
        self.assertAlmostEqual(metriques.couverture_jugee(["a", "x"], {"a"}, 2), 0.5)
        self.assertEqual(metriques.couverture_jugee([], {"a"}, 2), 0.0)
        self.assertAlmostEqual(metriques.centile([10, 20, 30, 40], 50), 25)
        self.assertEqual(metriques.centile([], 95), 0.0)


class BarriereTests(unittest.TestCase):
    def test_comprehension_reports_only_fields_that_differ(self):
        attendu = {"kinds": ["series", "movies"], "genres": ["Comedia"]}
        conforme = PromptFilters(kinds=("movies", "series"), genres=["Comedia"])
        self.assertEqual(evaluer.ecarts_comprehension(conforme, attendu), {})
        ecarts = evaluer.ecarts_comprehension(PromptFilters(kinds=("movies",), genres=["Comedia"]), attendu)
        self.assertEqual(list(ecarts), ["kinds"])

    def test_gate_allows_the_tolerance_and_requires_beating_bm25(self):
        reference = {"tolerance": 0.02, "metriques": {"ndcg_10": 0.70, "comprehension": 1.0}}

        def resultats(ndcg, bm25=0.6):
            return {"modele": {"ndcg_10": ndcg}, "mots_cles": {"ndcg_10": bm25}, "structurees": {"comprehension": 1.0}}

        self.assertTrue(all(c[3] for c in evaluer.appliquer_barriere(resultats(0.685), reference)))
        controles = evaluer.appliquer_barriere(resultats(0.67), reference)
        self.assertEqual([c[0] for c in controles if not c[3]], ["NDCG@10"])
        controles = evaluer.appliquer_barriere(resultats(0.70, bm25=0.72), reference)
        self.assertEqual([c[0] for c in controles if not c[3]], ["NDCG@10 supérieur à BM25"])

    def test_gate_ignores_queries_added_since_the_reference(self):
        def ligne(identifiant, ndcg):
            return {"id": identifiant, "modele": {"ndcg_10": ndcg}, "mots_cles": {"ndcg_10": 0.1}}

        details = {"semantiques": [ligne("d01", 0.8), ligne("d02", 0.6), ligne("d09", 0.0)],
                   "structurees": [{"id": "s01", "ecarts": {}, "respect": 1.0}, {"id": "s02", "ecarts": {"kinds": 1}, "respect": 0.5}]}
        reference = {"requetes": {"semantiques": ["d01", "d02"], "structurees": ["s01"]}}
        communs, nouvelles = evaluer.comparables(details, reference)
        self.assertAlmostEqual(communs["modele"]["ndcg_10"], 0.7)
        self.assertEqual(communs["structurees"], {"comprehension": 1.0, "respect_filtres": 1.0})
        self.assertEqual(nouvelles, ["d09", "s02"])
        self.assertEqual(evaluer.comparables(details, {})[1], [])


class DockerDevTests(unittest.TestCase):
    def test_test_catalog_gives_back_the_frozen_semantic_text(self):
        titres = [titre("movies", 1, "Navidad en casa", "Navidad en casa Comedia Una comedia de navidad."),
                  titre("series", 2, "Robo total", "Robo total Crimen Un robo perfecto.", ("Crimen",)),
                  titre("movies", 3, "Sin géneros", "Sin géneros Una historia.", genres=(), votes=500)]
        choisis = catalogue_essai.selectionner(titres, films=1, series=1)
        self.assertEqual([t["tmdb_id"] for t in choisis], [3, 2])
        with tempfile.TemporaryDirectory() as dossier:
            store = catalogue_essai.construire(Path(dossier) / "catalog.db", choisis)
            obtenus = store.semantic_titles()
        for attendu in choisis:
            obtenu = obtenus[(attendu["kind"], attendu["tmdb_id"])]
            self.assertEqual({c: obtenu[c] for c in ("text", "genres", "providers", "year", "votes")},
                             {c: attendu[c] for c in ("text", "genres", "providers", "year", "votes")})

    def test_smoke_test_rejects_the_most_voted_fallback(self):
        ia = '<strong>Entendí:</strong> x <p>Orden: por parecido con lo que pediste</p>'
        self.assertTrue(tests_fumee.ia_semantique(ia))
        degrade = '<strong>Entendí:</strong> x <p>Orden: más votados en TMDB</p><p>⚠ Falta descargar el modelo de IA.</p>'
        self.assertFalse(tests_fumee.ia_semantique(degrade))
        self.assertFalse(tests_fumee.ia_semantique('<div class="alert alert-warning">Error</div>'))


if __name__ == "__main__":
    unittest.main()
