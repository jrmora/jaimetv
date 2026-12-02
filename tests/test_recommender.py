import hashlib
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock

import numpy as np

from app import create_app
from catalog import fingerprint
from recommender import PAGE_SIZE, TitleLookup, looks_like_title, saga_names
from tmdb import TMDBClient, TMDBError
from test_app import snapshot


def unit(*weights):
    vector = np.zeros(384, dtype=np.float32)
    vector[:len(weights)] = weights
    return vector / np.linalg.norm(vector)


class FakeEncoder:
    model_id = "fake-model"

    def __init__(self):
        self.reason = None
        self.queries = {}

    def unavailable_reason(self):
        return self.reason

    def encode(self, text):
        return self.queries[text]


class RecommenderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = create_app(Path(self.temp.name) / "catalog.db")
        self.store = self.app.config["CATALOG_STORE"]
        titles = [
            # record id, local name, TMDB id, genres, overview, votes, vector
            ("1", "Risas", 1, ["Comedia"], "Una comedia.", 50, unit(1)),
            ("2", "Risas 2", 2, ["Comedia"], "La secuela.", 40, unit(1)),
            ("3", "Bromas", 3, ["Comedia"], "Bromas pesadas.", 10, unit(0.9, 0.1)),
            ("4", "Crimen", 4, ["Crimen", "Drama"], "Un robo.", 100, unit(0, 1)),
            ("5", "Sin sinopsis", 5, ["Comedia"], "", 200, unit(1)),
            ("6", "Чужой", 6, ["Comedia"], "Otra comedia.", 300, unit(1)),
            ("7", "Parodia", 7, ["Comedia"], "Otra historia.", 5, unit(0.5, 0.5)),
            *((str(100 + number), f"Extra {number}", 100 + number, ["Comedia"], "Relleno.", 1, None) for number in range(25)),
        ]
        data = snapshot()
        data["movies"] = [{"stream_id": int(record_id), "name": name} for record_id, name, *_ in titles]
        data["series"] = [{"series_id": 20, "name": "Serie"}]
        self.store.replace(data)
        for record_id, name, tmdb_id, genres, overview, votes, vector in titles:
            self.match("movies", record_id, tmdb_id, name, genres, overview, votes, vector)
        self.match("series", "20", 20, "Serie", ["Comedia"], "Una serie.", 30, unit(0, 0, 1))
        self.encoder = FakeEncoder()
        self.recommender = self.app.config["RECOMMENDER"]
        self.recommender.encoder = self.encoder
        self.lookup = Mock(return_value=[])
        self.recommender.title_lookup = self.lookup

    KEYWORDS = {"1": ["parody", "spoof"], "7": ["parody", "spoof"]}

    def match(self, kind, record_id, tmdb_id, title, genres, overview, votes, vector):
        raw = self.store.detail(kind, record_id)["data"]
        payload = {"status": "matched", "id": tmdb_id, "title": title, "genres": genres, "overview": overview,
                   "votes": votes, "rating": 7, "release_date": "2020-01-01",
                   "keywords": self.KEYWORDS.get(record_id, []) if kind == "movies" else [],
                   "providers": {"flatrate": ["Netflix"] if record_id == "1" else []}}
        self.store.save_tmdb(kind, record_id, "CA", fingerprint(raw), payload)
        if vector is not None:
            text = self.store.semantic_documents()[(kind, tmdb_id)]
            self.store.save_semantic_vector(kind, tmdb_id, "fake-model", hashlib.sha256(text.encode()).hexdigest(),
                                            vector.tobytes())

    def titles(self, prompt, page=1):
        return [item["title"] for item in self.recommender.recommend(prompt, page)["items"]]

    def test_strict_filters_rank_by_votes_and_paginate(self):
        result = self.recommender.recommend("comedias")
        self.assertEqual((result["order"], result["total"], result["pages"]), ("votes", 31, 2))
        self.assertEqual([item["title"] for item in result["items"][:5]], ["Sin sinopsis", "Risas", "Risas 2", "Serie", "Bromas"])
        self.assertEqual(len(result["items"]), PAGE_SIZE)
        self.assertEqual(len(self.titles("comedias", page=2)), 11)
        self.assertEqual(self.recommender.recommend("comedias", page=99)["page"], 2)
        self.assertEqual(self.titles("comedias en Netflix"), ["Risas"])
        self.assertNotIn("Чужой", self.titles("comedias"), "non-Latin titles stay in their own catalog")

    def test_free_text_ranks_described_indexed_titles_by_meaning(self):
        self.encoder.queries["algo absurdo"] = unit(1)
        result = self.recommender.recommend("algo absurdo")
        self.assertEqual(result["order"], "similar")
        self.assertEqual([item["title"] for item in result["items"]][:3], ["Risas", "Risas 2", "Bromas"])
        self.assertNotIn("Sin sinopsis", [item["title"] for item in result["items"]])
        self.assertIn("25 títulos sin indexar", result["notes"][0])

    def test_similar_to_a_title_keeps_its_genres_and_drops_its_saga(self):
        result = self.recommender.recommend("parecido a Risas")
        self.assertEqual((result["order"], result["reference"]["title"]), ("similar", "Risas"))
        # Parodia has a weaker synopsis match than Bromas but shares Risas' TMDB keywords.
        self.assertEqual([item["title"] for item in result["items"]][:3], ["Parodia", "Bromas", "Serie"])
        self.assertFalse({"Risas", "Risas 2", "Crimen"} & {item["title"] for item in result["items"]})
        missing = self.recommender.recommend("parecido a Película inventada")
        self.assertEqual(missing["items"], [])
        self.assertIn("No encontré «Película inventada»", missing["notes"][0])

    def test_topics_filter_on_synopsis_without_the_model(self):
        self.assertEqual(self.titles("comedias de navidad"), [])
        self.match("movies", "3", 3, "Bromas", ["Comedia"], "Bromas pesadas en Nochebuena.", 10, unit(0.9, 0.1))
        self.recommender.catalog = None
        self.assertEqual(self.titles("comedias de navidad"), ["Bromas"])

    def test_reference_named_differently_is_found_through_tmdb(self):
        self.lookup.return_value = [("movies", 999, "No está"), ("movies", 1, "Risas"), ("movies", 3, "Bromas")]
        result = self.recommender.recommend("parecido a Volver a reír")
        self.assertEqual(result["reference"]["title"], "Risas")
        self.assertIn("Parecido a: Risas (buscaste «Volver a reír»)", result["understood"])
        titles = [item["title"] for item in result["items"]]
        self.assertEqual(titles[0], "Parodia")
        self.assertNotIn("Bromas", titles, "TMDB's other answers for the typed name are the saga")
        self.lookup.return_value = [("movies", 999, "Harry Potter")]
        result = self.recommender.recommend("parecido a Harry Potter")
        self.assertEqual(result["items"], [])
        self.assertIn("«Harry Potter» (Harry Potter) está en TMDB, pero no en tu catálogo.", result["notes"])
        self.lookup.return_value = None
        self.assertIn("no se pudo consultar TMDB a tiempo", self.recommender.recommend("parecido a Otra")["notes"][0])
        self.lookup.reset_mock()
        self.recommender.recommend("parecido a Risas")
        self.lookup.assert_not_called()

    def test_saga_names_drop_subtitles_and_numbering(self):
        self.assertEqual(saga_names(["fast & furious x"]), ["fast & furious x", "fast & furious"])
        self.assertEqual(saga_names(["regreso al futuro ii"]), ["regreso al futuro ii", "regreso al futuro"])
        self.assertEqual(saga_names(["alien: el octavo pasajero"]), ["alien: el octavo pasajero", "alien"])
        self.assertEqual(saga_names(["toy story 3"]), ["toy story 3", "toy story"])
        self.assertEqual(saga_names(["up 2"]), ["up 2"], "too short to be a saga name")
        self.assertEqual(saga_names(["el padrino"]), ["el padrino"])

    def test_title_lookup_caches_answers_waits_briefly_and_retries_errors(self):
        client = Mock()
        client.find_titles.return_value = [("movies", 105, "Regreso al futuro")]
        lookup = TitleLookup(lambda: client, timeout=1)
        self.assertEqual(lookup("Volver al  futuro"), [("movies", 105, "Regreso al futuro")])
        self.assertEqual(lookup("volver al futuro"), [("movies", 105, "Regreso al futuro")])
        client.find_titles.assert_called_once()
        client.find_titles.side_effect = TMDBError("TMDB limitado")
        self.assertIsNone(lookup("otra"))
        client.find_titles.side_effect = None
        client.find_titles.return_value = []
        self.assertEqual(lookup("otra"), [], "errors are not cached")
        release = threading.Event()
        client.find_titles.side_effect = lambda query: release.wait(5) and [("series", 1, "Lenta")]
        slow = TitleLookup(lambda: client, timeout=0.05)
        self.assertIsNone(slow("lenta"))
        release.set()
        deadline = time.monotonic() + 5
        while slow("lenta") is None:
            self.assertLess(time.monotonic(), deadline)
        self.assertEqual(slow("lenta"), [("series", 1, "Lenta")], "a late answer serves the next request")

    def test_tmdb_title_search_keeps_movies_and_series_in_order(self):
        client = TMDBClient.__new__(TMDBClient)
        client.get = Mock(return_value={"results": [
            {"media_type": "person", "id": 1, "name": "Actor"},
            {"media_type": "movie", "id": 105, "title": "Regreso al futuro"},
            {"media_type": "tv", "id": 4745, "name": "Regreso al futuro"},
            {"media_type": "movie", "id": 0, "title": "Inválida"},
        ]})
        self.assertEqual(client.find_titles("volver al futuro"),
                         [("movies", 105, "Regreso al futuro"), ("series", 4745, "Regreso al futuro")])
        self.assertEqual(client.get.call_args.args[0], "search/multi")
        client.get.return_value = {"results": "x"}
        with self.assertRaises(TMDBError):
            client.find_titles("x")

    def test_without_the_model_strict_filters_still_answer(self):
        self.encoder.reason = "La IA no está instalada en este servidor."
        result = self.recommender.recommend("parecido a Risas")
        self.assertEqual(result["order"], "votes")
        self.assertEqual([item["title"] for item in result["items"]][:3], ["Sin sinopsis", "Serie", "Bromas"])
        self.assertIn("Se muestran los más votados", result["notes"][0])
        self.assertEqual(self.titles("comedias")[0], "Sin sinopsis")

    def test_unseen_uses_any_watched_copy(self):
        self.store.set_watched("movies", "1", True)
        self.recommender.invalidate()
        self.assertNotIn("Risas", self.titles("comedias que no he visto"))
        self.assertIn("Risas", self.titles("comedias"))

    def test_stale_copy_answers_while_reloading(self):
        first = self.recommender.snapshot()
        self.recommender.invalidate()
        self.assertIs(self.recommender.snapshot(), first)
        deadline = time.monotonic() + 5
        while self.recommender.snapshot() is first:
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.01)

    def test_short_names_go_to_the_classic_search(self):
        for prompt, title in (("Matrix", True), ("Tom Hanks", True), ("El señor de los anillos", True),
                              ("algo divertido", False), ("una comedia", False), ("parecido a Matrix", False),
                              ("Quiero ver algo de miedo", False), ("", False)):
            with self.subTest(prompt=prompt):
                self.assertEqual(looks_like_title(prompt, self.recommender.parse(prompt)), title)


if __name__ == "__main__":
    unittest.main()
