import json
import tempfile
import unittest
from pathlib import Path

from app import create_app
from catalog import fingerprint
from chaine.suivi import caracteristiques, rapport
from prompt_filters import parse_prompt
from test_app import snapshot
from test_pick import FakeEncoder


def entree(created_at, mode="ai", page=1, total=1, results=(("movies", "10", 1, 0.8),), order_used="similar",
           error=None, duration_ms=100.0):
    return {"created_at": created_at, "prompt": "x", "mode": mode, "page": page, "language": "es",
            "order_used": order_used, "filters": None, "total": total, "results": [list(r) for r in results],
            "error": error, "duration_ms": duration_ms}


class CaracteristiquesTests(unittest.TestCase):
    def test_reference_features_match_what_pick_logs_in_production(self):
        with tempfile.TemporaryDirectory() as dossier:
            app = create_app(Path(dossier) / "catalog.db")
            store = app.config["CATALOG_STORE"]
            store.replace(snapshot())
            raw = store.detail("movies", "10")["data"]
            store.save_tmdb("movies", "10", "CA", fingerprint(raw), {
                "status": "matched", "id": 1, "title": raw["name"], "genres": ["Comedia"], "overview": "Sinopsis.",
                "votes": 50, "rating": 7})
            app.config["RECOMMENDER"].encoder = FakeEncoder()
            app.config["RECOMMENDER"].title_lookup = lambda query: []
            requete = "comedias de los 90 que no he visto"
            self.assertEqual(app.test_client().get("/pick", query_string={"q": requete}).status_code, 200)
            with store.connect() as db:
                journal = json.loads(db.execute("SELECT filters FROM pick_log").fetchone()[0])
        attendu = caracteristiques.filtres_comme_journal(parse_prompt(requete))
        self.assertEqual({cle: journal[cle] for cle in attendu}, attendu)
        ligne = caracteristiques.caracteristiques(requete, "ai", journal)
        self.assertEqual((ligne["intention"], ligne["genres"], ligne["periode"], ligne["non_vu"], ligne["mots"]),
                         ("filtres seulement", 1, "oui", "oui", 8))

    def test_classic_search_has_no_filters(self):
        ligne = caracteristiques.caracteristiques("Tom Hanks", "search", None)
        self.assertEqual((ligne["mode"], ligne["intention"], ligne["types"], ligne["genres"]),
                         ("recherche", "recherche par titre", "—", 0))


class IndicateursTests(unittest.TestCase):
    def test_indirect_signal_counts_only_titles_marked_after_the_request(self):
        export = {"journal": [entree("2026-12-10T10:00:00+00:00"),
                              entree("2026-12-10T12:00:00+00:00", results=(("series", "20", 2, 0.5),)),
                              entree("2026-12-10T10:00:00+00:00", page=2),
                              entree("2026-12-10T13:00:00+00:00", mode="search", total=0, results=(), order_used=None)],
                  "vus": [["movies", "10", "2026-12-10T11:00:00+00:00"]],
                  "liste": [["series", "20", "2026-12-10T11:30:00+00:00"]]}
        mesures = rapport.indicateurs(export)
        self.assertEqual(mesures["requetes"], 3)
        self.assertAlmostEqual(mesures["part_ia"], 2 / 3)
        self.assertAlmostEqual(mesures["sans_resultat"], 1 / 3)
        self.assertAlmostEqual(mesures["signal_indirect"], 1 / 2)
        self.assertAlmostEqual(mesures["score_premier"], (0.8 + 0.5) / 2)

    def test_empty_journal(self):
        mesures = rapport.indicateurs({"journal": [], "vus": [], "liste": []})
        self.assertEqual(mesures["requetes"], 0)
        self.assertIsNone(mesures["signal_indirect"])


class DeriveTests(unittest.TestCase):
    def test_drifted_columns_follow_each_method_and_threshold(self):
        mesures = [{"metric_name": "DriftedColumnsCount(drift_share=0.5)", "value": {"count": 2.0, "share": 0.5}},
                   {"metric_name": "ValueDrift(column=longueur,method=K-S p_value,threshold=0.05)", "value": 0.01},
                   {"metric_name": "ValueDrift(column=mode,method=chi-square p_value,threshold=0.05)", "value": 0.4},
                   {"metric_name": "ValueDrift(column=mots,method=Wasserstein distance (normed),threshold=0.1)",
                    "value": 0.2}]
        self.assertEqual(rapport.colonnes_derivees(mesures), (0.5, ["longueur", "mots"]))

    def test_no_alert_below_the_minimum_number_of_requests(self):
        self.assertEqual(rapport.verdict(rapport.MINIMUM_REQUETES - 1, 1.0), ("données insuffisantes", False))
        self.assertEqual(rapport.verdict(rapport.MINIMUM_REQUETES, rapport.SEUIL_DERIVE), ("dérive détectée", True))
        self.assertEqual(rapport.verdict(rapport.MINIMUM_REQUETES, 0.2), ("pas de dérive", False))


if __name__ == "__main__":
    unittest.main()
