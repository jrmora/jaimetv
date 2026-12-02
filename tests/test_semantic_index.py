import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from app import create_app
from catalog import fingerprint
from semantic_jobs import SemanticIndexer
from test_app import snapshot
from tmdb import TMDBError
from tmdb_jobs import TMDBBatch


class FakeEncoder:
    model_id = "fake-model"

    def __init__(self):
        self.encoded = []
        self.downloads = 0
        self.installed = None
        self.is_downloaded = True
        self.on_encode = None

    def installed_reason(self):
        return self.installed

    def unavailable_reason(self):
        return self.installed or (None if self.is_downloaded else "Falta descargar el modelo de IA.")

    def downloaded(self):
        return self.is_downloaded

    def download(self):
        self.downloads += 1
        self.is_downloaded = True

    def encode(self, text):
        self.encoded.append(text)
        if self.on_encode:
            self.on_encode()
        vector = np.zeros(384, dtype=np.float32)
        vector[len(self.encoded)] = 1
        return vector


class SemanticIndexTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = create_app(Path(self.temp.name) / "catalog.db")
        self.store = self.app.config["CATALOG_STORE"]
        self.data = snapshot()
        self.data["movies"] = [
            {"stream_id": 1, "name": "Uno"}, {"stream_id": 2, "name": "Uno (copia)"},
            {"stream_id": 3, "name": "Tres"}, {"stream_id": 4, "name": "Sin TMDB"}, {"stream_id": 5, "name": "Dudosa"},
        ]
        self.store.replace(self.data)
        self.match("1", {"id": 100, "title": "Uno", "genres": ["Drama"]})
        self.match("2", {"id": 100, "title": "Uno", "genres": ["Drama"], "overview": "Una historia."})
        self.match("3", {"id": 300, "title": "Tres", "genres": ["Comedia"], "overview": "Risas."})
        self.match("5", {"id": 500, "title": "Dudosa"}, status="candidates")
        self.encoder = FakeEncoder()
        self.indexer = self.app.config["SEMANTIC_INDEXER"]
        self.indexer.encoder = self.encoder

    def match(self, record_id, payload, status="matched"):
        raw = self.store.detail("movies", record_id)["data"]
        self.store.save_tmdb("movies", record_id, "CA", fingerprint(raw), {"status": status, **payload})

    def wait(self, indexer=None):
        indexer = indexer or self.indexer
        deadline = time.monotonic() + 5
        while indexer.status()["status"] == "running":
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.01)
        return indexer.status()

    def test_documents_group_copies_and_only_stale_vectors_are_pending(self):
        documents = self.store.semantic_documents()
        self.assertEqual(documents, {
            ("movies", 100): "Uno Drama Una historia.",
            ("movies", 300): "Tres Comedia Risas.",
        })
        pending, total = self.store.semantic_pending("m1")
        self.assertEqual((len(pending), total), (2, 2))
        for kind, tmdb_id, _, digest in pending:
            self.store.save_semantic_vector(kind, tmdb_id, "m1", digest, b"v")
        self.assertEqual(self.store.semantic_pending("m1")[0], [])
        self.assertEqual(self.store.semantic_coverage("m1"), {"total": 2, "indexed": 2})
        self.match("3", {"id": 300, "title": "Tres", "genres": ["Comedia"], "overview": "Otra sinopsis."})
        self.assertEqual([item[1] for item in self.store.semantic_pending("m1")[0]], [300])
        self.assertEqual(len(self.store.semantic_pending("m2")[0]), 2)
        self.data["movies"] = [movie for movie in self.data["movies"] if movie["stream_id"] != 3]
        self.store.replace(self.data)
        self.store.semantic_pending("m1")
        self.assertEqual(self.store.semantic_vector_count(), 1)

    def test_manual_run_downloads_once_and_stores_vectors(self):
        self.encoder.is_downloaded = False
        self.assertTrue(self.indexer.start())
        state = self.wait()
        self.assertEqual((state["status"], state["processed"], state["total"]), ("completed", 2, 2))
        self.assertEqual(self.encoder.downloads, 1)
        self.assertEqual(self.store.semantic_coverage("fake-model"), {"total": 2, "indexed": 2})
        self.assertTrue(self.indexer.start())
        self.assertEqual((self.wait()["total"], len(self.encoder.encoded)), (0, 2))

    def test_automatic_runs_only_once_the_index_exists(self):
        self.assertFalse(self.indexer.start(automatic=True))
        self.indexer.start()
        self.wait()
        self.match("4", {"id": 400, "title": "Cuatro", "overview": "Nueva."})
        self.assertTrue(self.indexer.start(automatic=True))
        self.assertEqual((self.wait()["processed"], self.encoder.encoded[-1]), (1, "Cuatro Nueva."))
        self.encoder.installed = "La IA no está instalada en este servidor."
        self.assertFalse(self.indexer.start(automatic=True))

    def test_failures_and_cancellation_keep_saved_vectors(self):
        self.encoder.installed = "La IA no está instalada en este servidor."
        self.indexer.start()
        self.assertEqual(self.wait()["error"], "La IA no está instalada en este servidor.")
        self.encoder.installed = None
        self.encoder.on_encode = self.indexer.cancel
        self.indexer.start()
        state = self.wait()
        self.assertEqual((state["status"], state["processed"]), ("cancelled", 1))
        self.assertEqual(self.store.semantic_vector_count(), 1)

    def test_admin_endpoint_reports_and_starts_the_job(self):
        client = self.app.test_client()
        page = client.get("/admin").get_data(as_text=True)
        self.assertIn('id="admin-tab-ai"', page)
        self.assertIn("semantic-admin.js", page)
        state = client.get("/api/semantic/index?coverage=1").json
        self.assertEqual((state["status"], state["installed"], state["reason"]), ("idle", True, None))
        self.assertEqual(state["coverage"], {"total": 2, "indexed": 0})
        self.assertNotIn("coverage", client.get("/api/semantic/index").json)
        with client.session_transaction() as session:
            csrf = session["sync_csrf"]
        self.assertEqual(client.post("/api/semantic/index", data={"action": "start"}).status_code, 400)
        self.assertEqual(client.post("/api/semantic/index", data={"action": "x", "csrf": csrf}).status_code, 400)
        self.assertEqual(client.post("/api/semantic/index", data={"csrf": csrf}).status_code, 202)
        self.wait()
        with patch.object(self.indexer, "start", return_value=False):
            self.assertEqual(client.post("/api/semantic/index", data={"csrf": csrf}).status_code, 409)
        self.encoder.installed = "La IA no está instalada en este servidor."
        response = client.post("/api/semantic/index", data={"csrf": csrf})
        self.assertEqual((response.status_code, response.json["error"]), (503, self.encoder.installed))

    def test_sync_and_tmdb_batches_trigger_incremental_indexing(self):
        with patch.object(self.indexer, "start") as start:
            self.app.config["TMDB_BATCH"].on_finish()
            start.assert_called_once_with(automatic=True)
        finished = Mock()
        batch = TMDBBatch(self.store, Mock(), on_finish=finished)
        batch.run("movies", 1, Mock(side_effect=TMDBError("sin red")))
        finished.assert_called_once_with()

        provider = Mock()
        provider.download.return_value = self.data
        self.app.config["XTREAM_CLIENT_FACTORY"] = Mock(return_value=provider)
        client = self.app.test_client()
        client.get("/admin")
        with client.session_transaction() as session:
            csrf = session["sync_csrf"]
        started = threading.Event()
        with patch.object(self.indexer, "start", side_effect=lambda **_: started.set()) as start:
            self.assertEqual(client.post("/api/sync", data={"csrf": csrf}).status_code, 202)
            self.assertTrue(started.wait(5))
            start.assert_called_once_with(automatic=True)


if __name__ == "__main__":
    unittest.main()
