import unittest

from prompt_filters import parse_prompt, shares_genre

PLATFORMS = ["Netflix", "Netflix Standard with Ads", "Disney Plus", "Amazon Prime Video", "Crave"]


class PromptFiltersTests(unittest.TestCase):
    def parse(self, prompt):
        return parse_prompt(prompt, PLATFORMS)

    def test_reference_prompts_become_strict_filters(self):
        result = self.parse("Quiero solo series de ciencia ficción.")
        self.assertEqual((result.kinds, result.genres, result.free_text), (("series",), ["ciencia ficción"], False))
        self.assertTrue(result.matches("series", ["Sci-Fi & Fantasy", "Drama"]))
        self.assertFalse(result.matches("movies", ["Ciencia ficción"]))
        self.assertFalse(result.matches("series", ["Drama"]))

        result = self.parse("Recomiéndame películas de comedia disponibles en Netflix.")
        self.assertEqual((result.kinds, result.genres, result.providers), (("movies",), ["comedia"], ["Netflix"]))
        self.assertTrue(result.matches("movies", ["Comedia"], ["Netflix Standard with Ads"]))
        self.assertFalse(result.matches("movies", ["Comedia"], ["Crave"]))

        result = self.parse("Solo series estrenadas después de 2020.")
        self.assertEqual((result.kinds, result.year_min, result.year_max, result.free_text), (("series",), 2021, None, False))
        self.assertFalse(result.matches("series", year=2020))
        self.assertFalse(result.matches("series", year=None))

    def test_runtime_applies_to_movies_only(self):
        result = self.parse("Dame una comedia de menos de 90 minutos.")
        self.assertEqual((result.kinds, result.runtime_max), (("movies",), 89))
        self.assertTrue(result.matches("movies", ["Comedia"], runtime=89))
        self.assertFalse(result.matches("movies", ["Comedia"], runtime=90))
        self.assertFalse(result.matches("movies", ["Comedia"], runtime=None))
        self.assertIn("Solo las películas", result.notes[0])
        result = self.parse("Una película entre 1990 y 1999 que dure menos de hora y media")
        self.assertEqual((result.year_min, result.year_max, result.runtime_max), (1990, 1999, 89))

    def test_reference_title_and_unverifiable_negation(self):
        result = self.parse("Quiero algo parecido a Scary Movie, pero no muy violento.")
        self.assertEqual(result.reference, "Scary Movie")
        self.assertIn("no muy violento", result.notes[0])
        self.assertNotIn("violento", result.query)
        result = self.parse("Recomiéndame algo parecido a La nebulosa de los lunes 9843.")
        self.assertEqual((result.reference, result.year_min), ("La nebulosa de los lunes 9843", None))

    def test_unknown_platform_returns_nothing(self):
        result = self.parse("Busco series de ciencia ficción disponibles en CineNube.")
        self.assertEqual((result.providers, result.unknown_providers), ([], ["CineNube"]))
        self.assertFalse(result.matches("series", ["Sci-Fi & Fantasy"], ["Netflix"]))

    def test_subjective_text_is_kept_for_semantic_ranking(self):
        result = self.parse("Quiero una película de misterio con un ambiente oscuro.")
        self.assertTrue(result.free_text)
        self.assertIn("ambiente oscuro", result.query)
        self.assertNotIn("película", result.query)

    def test_genre_exclusion_aliases_decades_and_unseen(self):
        result = self.parse("Comedia romántica sin drama en Disney+ o Prime Video")
        self.assertEqual((result.genres, result.excluded_genres), (["comedia", "romance"], ["drama"]))
        self.assertEqual(result.providers, ["Disney Plus", "Amazon Prime Video"])
        self.assertFalse(result.matches("movies", ["Comedia", "Romance", "Drama"], ["Disney Plus"]))
        result = self.parse("Una película de terror de los 80 que no he visto")
        self.assertEqual((result.year_min, result.year_max, result.unseen), (1980, 1989, True))
        self.assertFalse(result.matches("movies", ["Terror"], year=1985, watched=True))

    def test_series_horror_uses_keywords_and_other_genres_fall_back(self):
        result = self.parse("Series de terror")
        self.assertEqual((result.kinds, result.free_text, result.notes), (("series",), False, []))
        self.assertTrue(result.matches("series", ["Drama"], keywords=["supernatural horror"]))
        self.assertFalse(result.matches("series", ["Drama"], keywords=["terrorism"]))
        self.assertFalse(result.matches("series", ["Drama"]))
        self.assertEqual(self.parse("Algo de terror").kinds, ("movies", "series"))
        self.assertFalse(self.parse("Comedia sin terror").matches("series", ["Comedia"], keywords=["zombie"]))
        self.assertEqual(self.parse("Algo musical").kinds, ("movies",))
        result = self.parse("Series musicales")
        self.assertEqual(result.kinds, ("series",))
        self.assertTrue(result.free_text)
        self.assertTrue(result.matches("series", ["Drama"]))

    def test_topics_use_keywords_or_spanish_text_and_viewing_time_is_ignored(self):
        result = self.parse("Comedias de navidad de domingo en la mañana")
        self.assertEqual((result.genres, result.themes, result.free_text), (["comedia"], ["navidad"], False))
        self.assertIn("Tema: navidad", result.describe())
        self.assertTrue(result.matches("movies", ["Comedia"], keywords=["christmas eve"]))
        self.assertTrue(result.matches("movies", ["Comedia"], text="un nino pasa la nochebuena solo en casa"))
        self.assertFalse(result.matches("movies", ["Comedia"], keywords=["holiday"], text="unas vacaciones de risa"))
        self.assertEqual(self.parse("series de vampiros").themes, ["vampiros"])

    def test_for_kids_needs_a_childrens_genre_or_a_nature_documentary_and_nothing_adult(self):
        result = self.parse("Documentales para ver con niños")
        self.assertEqual((result.genres, result.kids, result.free_text), (["documental"], True, False))
        self.assertIn("Para niños", result.describe())
        self.assertTrue(result.matches("movies", ["Documental"], keywords=["wildlife", "elephant"]))
        self.assertTrue(result.matches("series", ["Documental", "Animación"]))
        self.assertFalse(result.matches("movies", ["Documental"], keywords=["politics"]))
        self.assertFalse(result.matches("movies", ["Documental", "Crimen"], keywords=["nature"]))
        self.assertFalse(result.matches("series", ["Documental", "Familia"], keywords=["serial killer"]))
        for prompt in ("algo para ver con los peques", "una serie infantil", "comedias para mis hijos"):
            self.assertTrue(self.parse(prompt).kids, prompt)
        self.assertFalse(self.parse("Una película sobre niños perdidos").kids)

    def test_racism_is_a_topic_but_interracial_relationships_are_not(self):
        result = self.parse("Relacionados con la segregacion racial en estados unidos")
        self.assertEqual(result.themes, ["racismo"])
        self.assertTrue(result.matches("movies", ["Drama"], keywords=["racial segregation"]))
        self.assertTrue(result.matches("movies", ["Drama"], text="la lucha por los derechos civiles en alabama"))
        self.assertFalse(result.matches("movies", ["Romance"], keywords=["interracial marriage"]))
        self.assertEqual(self.parse("una película de carreras de caballos").themes, [])

    def test_ni_after_a_negation_excludes_too(self):
        result = self.parse("comedias sin terror ni drama")
        self.assertEqual((result.genres, result.excluded_genres), (["comedia"], ["terror", "drama"]))
        result = self.parse("Películas basadas en hechos reales, antes de 1980, que no sean documentales ni películas bélicas.")
        self.assertEqual((result.kinds, result.genres, result.excluded_genres, result.themes, result.year_max),
                         (("movies",), [], ["documental", "bélica"], ["hechos reales"], 1979))
        self.assertTrue(result.matches("movies", ["Drama"], year=1965, keywords=["based on true story"]))
        self.assertFalse(result.matches("movies", ["Drama", "Bélica"], year=1965, keywords=["biography"]))

    def test_set_in_a_period_uses_tmdb_era_keywords_besides_the_release_year(self):
        result = self.parse("Películas ambientadas antes de 1980")
        self.assertTrue(result.setting)
        self.assertIn("Época: 1979 o anterior", result.describe())
        self.assertTrue(result.matches("movies", ["Drama"], year=2018, keywords=["1960s"]))
        self.assertTrue(result.matches("movies", ["Drama"], year=2006, keywords=["19th century"]))
        self.assertTrue(result.matches("movies", ["Drama"], year=1975))
        self.assertFalse(result.matches("movies", ["Drama"], year=2018, keywords=["1990s"]))
        released = self.parse("Películas estrenadas antes de 1980")
        self.assertFalse(released.setting)
        self.assertFalse(released.matches("movies", ["Drama"], year=2018, keywords=["1960s"]))

    def test_similar_titles_share_a_genre_across_kinds(self):
        self.assertTrue(shares_genre("movies", ["Ciencia ficción"], "series", ["Sci-Fi & Fantasy"]))
        self.assertFalse(shares_genre("movies", ["Comedia"], "series", ["Crimen", "Drama"]))
        self.assertFalse(shares_genre("series", ["Drama", "Crimen"], "movies", ["Drama", "Romance"]))
        self.assertTrue(shares_genre("movies", ["Drama"], "movies", ["Drama", "Romance"]))


if __name__ == "__main__":
    unittest.main()
