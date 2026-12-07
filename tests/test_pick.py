import json
import re
import sqlite3
import tempfile
from contextlib import closing
import unittest
from pathlib import Path
from unittest.mock import patch

from app import create_app
from catalog import fingerprint
from recommender import PROMPT_EXAMPLES, looks_like_title
from semantic import SemanticUnavailable
from test_app import snapshot


class FakeEncoder:
    model_id = "fake-model"

    def unavailable_reason(self):
        return None


class PickPageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = create_app(Path(self.temp.name) / "catalog.db")
        self.store = self.app.config["CATALOG_STORE"]
        self.store.replace(snapshot())
        for kind, record_id, tmdb_id, genres, votes in (("movies", "10", 1, ["Comedia"], 50),
                                                        ("series", "20", 2, ["Comedia"], 30),
                                                        ("movies", "11", 3, ["Drama"], 90)):
            raw = self.store.detail(kind, record_id)["data"]
            self.store.save_tmdb(kind, record_id, "CA", fingerprint(raw), {
                "status": "matched", "id": tmdb_id, "title": raw["name"], "genres": genres,
                "overview": "Sinopsis.", "votes": votes, "rating": 7,
            })
        self.app.config["RECOMMENDER"].encoder = FakeEncoder()
        self.app.config["RECOMMENDER"].title_lookup = lambda query: []
        self.client = self.app.test_client()

    def page(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        return html[html.index("<main"):html.index("</main>")]

    def test_navigation_and_empty_page(self):
        self.assertIn('href="/pick">Pick film with AI</a>', self.client.get("/movies").get_data(as_text=True))
        page = self.page("/pick")
        self.assertIn('id="pick-prompt"', page)
        self.assertNotIn("catalog-card", page)
        for title, _, _, prompts in PROMPT_EXAMPLES:
            self.assertIn(f'<h3 class="h6 mb-1">{title}</h3>', page)
            for example in prompts:
                self.assertIn(f">{example}</a>", page)
        self.assertNotIn("pick-examples", self.page("/pick?q=comedias"))

    def test_each_example_goes_to_the_mode_it_illustrates(self):
        recommender = self.app.config["RECOMMENDER"]
        for _, _, mode, prompts in PROMPT_EXAMPLES:
            for example in prompts:
                with self.subTest(example=example):
                    self.assertEqual(looks_like_title(example, recommender.parse(example)), mode == "search")

    def test_ai_results_mix_kinds_and_each_card_keeps_its_kind(self):
        page = self.page("/pick?q=comedias")
        self.assertIn("<strong>Entendí:</strong> Género: comedia", page)
        self.assertIn("más votados en TMDB", page)
        cards = re.findall(r'<article class="catalog-card.*?</article>', page, re.S)
        self.assertEqual(len(cards), 2)
        self.assertIn("/catalog/movies/detail?id=10", cards[0])
        self.assertIn(">Película<", cards[0])
        self.assertIn("/catalog/series/detail?id=20", cards[1])
        self.assertIn(">Serie<", cards[1])
        self.assertIn('action="/catalog/series/20/watched"', cards[1])
        self.assertIn("/pick?q=comedias&amp;mode=search", page)
        self.assertIn("cards.js", self.client.get("/pick?q=comedias").get_data(as_text=True),
                      "broken posters need the catalog's placeholder handling")
        # SPA navigation keeps the first page's policy, so /pick must allow the same posters as catalog pages.
        for path in ("/pick?q=comedias", "/admin", "/movies"):
            self.assertIn("img-src 'self' data: http: https:", self.client.get(path).headers["Content-Security-Policy"])
        self.assertNotIn(">Película<", self.page("/movies"), "catalog pages keep their cards unchanged")

    def test_short_names_use_the_classic_search_and_can_switch(self):
        for url in ("/pick?q=Batman", "/pick?q=Batman&mode=search"):
            page = self.page(url)
            self.assertIn("Películas · 1", page)
            self.assertIn("Series · 1", page)
            self.assertIn("/pick?q=Batman&amp;mode=ai", page)
            self.assertNotIn("Entendí", page)
        self.assertIn("<strong>Entendí:</strong>", self.page("/pick?q=Batman&mode=ai"))

    def test_no_classic_match_falls_back_to_the_ai(self):
        page = self.page("/pick?q=Zzzqx")
        self.assertIn("No encontré títulos, actores ni directores con «Zzzqx»", page)
        self.assertIn("El índice de IA todavía no existe.", page)
        self.assertEqual(len(re.findall(r'<article class="catalog-card', page)), 3)

    def test_empty_ai_results_explain_what_to_do(self):
        page = self.page("/pick?q=comedias+de+navidad")
        self.assertIn("Ningún título del catálogo cumple lo que pediste.", page)
        self.assertNotIn("sincroniza el catálogo", page)

    def test_model_failures_are_shown_without_breaking_the_page(self):
        with patch.object(self.app.config["RECOMMENDER"], "recommend",
                          side_effect=SemanticUnavailable("No se pudo cargar el modelo.")):
            page = self.page("/pick?q=algo+raro+y+oscuro")
        self.assertIn("No se pudo cargar el modelo.", page)
        self.assertNotIn("catalog-card", page)

    def logged(self):
        with closing(sqlite3.connect(self.store.path)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute("SELECT * FROM pick_log ORDER BY id")]

    def test_each_request_is_logged_for_drift_monitoring(self):
        self.client.set_cookie("lang", "fr")
        self.page("/pick?q=comedias")
        self.page("/pick?q=Batman")
        self.page("/pick")
        ai, search = self.logged()
        self.assertEqual((ai["prompt"], ai["mode"], ai["page"], ai["order_used"], ai["total"], ai["language"]),
                         ("comedias", "ai", 1, "votes", 2, "fr"))
        self.assertEqual(json.loads(ai["filters"])["genres"], ["comedia"])
        self.assertEqual(json.loads(ai["results"]), [["movies", "10", 1, 50.0], ["series", "20", 2, 30.0]])
        self.assertIsNone(ai["error"])
        self.assertGreaterEqual(ai["duration_ms"], 0)
        self.assertRegex(ai["created_at"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00$")
        self.assertEqual((search["prompt"], search["mode"], search["total"], search["order_used"]), ("Batman", "search", 2, None))

    def test_model_failures_are_logged_and_logging_never_breaks_the_page(self):
        with patch.object(self.app.config["RECOMMENDER"], "recommend",
                          side_effect=SemanticUnavailable("No se pudo cargar el modelo.")):
            self.page("/pick?q=algo+raro+y+oscuro")
        self.assertEqual(self.logged()[0]["error"], "No se pudo cargar el modelo.")
        with patch.object(self.store, "log_pick", side_effect=sqlite3.OperationalError("database is locked")):
            self.assertIn("catalog-card", self.page("/pick?q=comedias"))

    def test_invalid_requests(self):
        for url in ("/pick?q=x&mode=other", "/pick?q=" + "a" * 301, "/pick?q=comedias&page=0"):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 400)


if __name__ == "__main__":
    unittest.main()
