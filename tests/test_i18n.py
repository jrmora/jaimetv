import json
import re
import tempfile
import unittest
from pathlib import Path

import i18n
from app import create_app

PLACEHOLDER = re.compile(r"\{(\w+)\}")


class TranslationCatalogTests(unittest.TestCase):
    def test_every_marked_message_is_translated_with_the_same_placeholders(self):
        messages = i18n.all_messages()
        self.assertGreater(len(messages), 100)
        for language in ("en", "fr"):
            translations = i18n.TRANSLATIONS[language]
            with self.subTest(language=language):
                self.assertEqual(sorted(messages - translations.keys()), [], "messages without translation")
                self.assertEqual(sorted(translations.keys() - messages), [], "translations no longer used")
                for source, translated in translations.items():
                    self.assertTrue(translated.strip(), source)
                    self.assertEqual(set(PLACEHOLDER.findall(source)), set(PLACEHOLDER.findall(translated)), source)

    def test_missing_translation_falls_back_to_spanish(self):
        self.assertEqual(i18n.gettext("Texto sin traducir {n}", language="en", n=3), "Texto sin traducir 3")
        self.assertEqual(i18n.gettext("Películas", language="en"), i18n.TRANSLATIONS["en"]["Películas"])


class LanguageSelectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.client = create_app(Path(self.temp.name) / "catalog.db").test_client()

    def test_spanish_is_the_default(self):
        page = self.client.get("/pick").get_data(as_text=True)
        self.assertIn('<html lang="es"', page)
        self.assertIn('<option value="es" lang="es" selected>Español</option>', page)
        self.assertNotIn("/i18n/", page)

    def test_selector_stores_the_language_and_returns_to_the_page(self):
        response = self.client.get("/language?lang=en&next=/pick?q=x")
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers["Location"], "/pick?q=x")
        self.assertIn("lang=en", response.headers["Set-Cookie"])
        page = self.client.get("/pick").get_data(as_text=True)
        self.assertIn('<html lang="en"', page)
        self.assertIn(">Movies</a>", page)
        self.assertIn('<option value="en" lang="en" selected>English</option>', page)
        self.assertRegex(page, r'src="/i18n/en\.js\?v=\w+"')

    def test_selector_rejects_unknown_languages_and_external_targets(self):
        for target in ("https://example.com", "//example.com", "/\\example.com"):
            response = self.client.get("/language", query_string={"lang": "de", "next": target})
            self.assertEqual(response.headers["Location"], "/movies")
            self.assertNotIn("Set-Cookie", response.headers)

    def test_script_messages_are_served_for_the_language(self):
        response = self.client.get("/i18n/fr.js")
        self.assertEqual(response.mimetype, "text/javascript")
        body = response.get_data(as_text=True)
        messages = json.loads(body[body.index("{"):body.rindex("}") + 1])
        self.assertEqual(messages.keys(), i18n.js_catalog("fr").keys())
        self.assertTrue(messages)
        self.assertEqual(self.client.get("/i18n/de.js").status_code, 404)

    def test_error_pages_and_api_errors_follow_the_language(self):
        self.client.set_cookie("lang", "fr")
        spanish = "Página inválida."
        response = self.client.get("/api/catalog/movies?view=cards&page=x")
        self.assertEqual(response.get_json()["error"], i18n.TRANSLATIONS["fr"][spanish])


if __name__ == "__main__":
    unittest.main()
