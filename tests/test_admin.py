import tempfile
import unittest
import re
import sqlite3
from contextlib import closing
from html import unescape
from urllib.parse import parse_qs, urlsplit
from pathlib import Path
from unittest.mock import patch

from app import create_app, system_report
from catalog import CatalogStore, fingerprint
from test_app import snapshot
from updater import write_state


class AdministrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = create_app(Path(self.temp.name) / "catalog.db")
        self.client = self.app.test_client()

    def test_controls_are_centralized_and_both_catalogs_supported(self):
        for kind in ("movies", "series"):
            response = self.client.get(f"/admin?kind={kind}")
            self.assertEqual(response.status_code, 200)
            for control in ("catalog-sync", "tmdb-batch-start",
                            "tmdb-batch-cancel", "tmdb-kind", "tmdb-batch-limit"):
                self.assertIn(f'id="{control}"'.encode(), response.data)
            self.assertIn(b"admin.js", response.data)
            self.assertNotIn(b'id="tmdb-directory"', response.data)
        for path in ("/movies", "/series", "/kids/movies"):
            response = self.client.get(path)
            self.assertIn(b'href="/admin"', response.data)
            for control in ("catalog-sync", "tmdb-directory", "tmdb-batch-start"):
                self.assertNotIn(f'id="{control}"'.encode(), response.data)
        self.assertEqual(self.client.get("/admin?kind=channels").status_code, 400)

    def test_diagnostic_console_allows_only_fixed_commands(self):
        page = self.client.get("/admin")
        self.assertIn(b'id="diagnostic-console"', page.data)
        with self.client.session_transaction() as session:
            csrf = session["sync_csrf"]
        for command in ("help", "status", "resources", "system", "requests"):
            response = self.client.post("/api/admin/console", data={"command": command, "csrf": csrf})
            self.assertEqual(response.status_code, 200, command)
            self.assertEqual(response.get_json()["command"], command)
        response = self.client.post("/api/admin/console", data={"command": "status; id", "csrf": csrf})
        self.assertEqual(response.status_code, 400)
        self.assertNotIn(str(self.app.config["CATALOG_STORE"].path), response.get_data(as_text=True))

    def test_diagnostic_console_requires_csrf(self):
        self.assertEqual(self.client.post("/api/admin/console", data={"command": "status"}).status_code, 400)

    def test_resources_command_works_without_posix_resource_module(self):
        self.client.get("/admin")
        with self.client.session_transaction() as session:
            csrf = session["sync_csrf"]
        with patch.dict("sys.modules", {"resource": None}):
            response = self.client.post("/api/admin/console", data={"command": "resources", "csrf": csrf})
        self.assertEqual(response.status_code, 200)
        self.assertIn("no disponible en este sistema", response.get_json()["output"])
        self.assertIn("Espacio libre en disco", response.get_json()["output"])

    def test_system_report_reads_linux_proc_files(self):
        proc = Path(self.temp.name) / "proc"
        (proc / "self").mkdir(parents=True)
        (proc / "meminfo").write_text(
            "MemTotal:         980000 kB\nMemFree:          100000 kB\nMemAvailable:     512000 kB\n"
            "HugePages_Total:       0\nSwapTotal:       2097148 kB\nSwapFree:        2000000 kB\n"
        )
        (proc / "self/status").write_text("Name:\tgunicorn\nVmPeak:\t  300000 kB\nVmRSS:\t  128000 kB\n")
        (proc / "cpuinfo").write_text("processor\t: 0\nflags\t\t: fpu sse4_2 avx avx2 fma\n")
        report = "\n".join(system_report(proc))
        for expected in ("total 957 MiB, disponible 500 MiB", "Swap: total 2048 MiB, libre 1953 MiB",
                         "Memoria actual de la aplicación: 125 MiB", "AVX2: sí", "Python: "):
            self.assertIn(expected, report)
        (proc / "cpuinfo").write_text("flags\t\t: fpu sse4_2 avx\n")
        self.assertIn("AVX2: no", "\n".join(system_report(proc)))
        missing = "\n".join(system_report(Path(self.temp.name) / "missing"))
        self.assertIn("Memoria del sistema: no disponible", missing)
        self.assertIn("AVX2: no disponible", missing)

    def test_catalog_backup_download_is_a_consistent_sqlite_snapshot(self):
        store = self.app.config["CATALOG_STORE"]
        store.replace(snapshot())
        page = self.client.get("/admin")
        self.assertIn(b'id="catalog-backup-download"', page.data)
        with self.client.session_transaction() as session:
            csrf = session["sync_csrf"]

        with self.client.post("/api/admin/catalog-backup", data={"csrf": csrf}) as response:
            self.assertEqual(response.status_code, 200)
            self.assertIn("attachment; filename=jaimetv-catalog-", response.headers["Content-Disposition"])
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            backup_data = response.data

        backup_path = Path(self.temp.name) / "downloaded-catalog.sqlite3"
        backup_path.write_bytes(backup_data)
        with closing(sqlite3.connect(backup_path)) as backup:
            self.assertEqual(backup.execute("SELECT COUNT(*) FROM movies").fetchone()[0], 4)
            self.assertEqual(backup.execute("SELECT COUNT(*) FROM series").fetchone()[0], 1)
            self.assertEqual(backup.execute("SELECT COUNT(*) FROM tmdb_metadata").fetchone()[0], 0)

    def test_catalog_backup_download_requires_csrf(self):
        self.assertEqual(self.client.post("/api/admin/catalog-backup").status_code, 400)

    def test_coverage_only_appears_in_administration(self):
        for kind in ("movies", "series"):
            page = self.client.get(f"/admin?kind={kind}").get_data(as_text=True)
            self.assertIn("Cobertura TMDB", page)
            self.assertIn('data-coverage-kind="movies"', page)
            self.assertIn('data-coverage-kind="series"', page)
        for path in ("/movies", "/series", "/kids/movies", "/kids/series", "/movies?foreign=1", "/series?foreign=1"):
            with patch.object(self.app.config["CATALOG_STORE"], "tmdb_coverage") as coverage:
                page = self.client.get(path).get_data(as_text=True)
            coverage.assert_not_called()
            self.assertNotIn("Cobertura TMDB", page)
            self.assertNotIn("títulos consultados", page)

    def test_update_button_only_on_admin_when_configured(self):
        with patch.dict("os.environ", {"IPTV_UPDATE_STATE": str(Path(self.temp.name) / "state")}):
            self.app = create_app(Path(self.temp.name) / "catalog.db")
        self.client = self.app.test_client()
        self.app.config["UPDATE_ENABLED"] = True
        page = self.client.get("/admin")
        self.assertIn(b'id="application-update"', page.data)
        self.assertNotIn(b'id="application-update"', self.client.get("/movies").data)

    def test_dates_are_persistent_and_separate_for_each_catalog(self):
        store = self.app.config["CATALOG_STORE"]
        with store.connect() as db:
            db.execute("INSERT INTO sync_metadata VALUES (1, ?)", ("2026-10-20T10:00:00+00:00",))
        store.save_provider_directory({"movies": ["Netflix"]})
        store.save_tmdb("movies", "1", "CA", "fingerprint", {
            "status": "matched", "checked_at": "2026-10-21T11:00:00+00:00",
        })
        store.save_tmdb("series", "2", "CA", "fingerprint", {
            "status": "missing", "checked_at": "2026-10-22T12:00:00+00:00",
        })
        reopened = CatalogStore(store.path)
        self.assertEqual(reopened.maintenance_dates("movies")["catalog"], "2026-10-20T10:00:00+00:00")
        self.assertIsNotNone(reopened.maintenance_dates("movies")["platforms"])
        self.assertIsNone(reopened.maintenance_dates("series")["platforms"])
        page = self.client.get("/admin").get_data(as_text=True)
        self.assertIn("2026-10-20 06:00:00 EDT · Montreal", page)
        self.assertIn("2026-10-21 07:00:00 EDT · Montreal", page)
        self.assertNotIn("2026-10-22 08:00:00 EDT · Montreal", page)
        series = self.client.get("/admin?kind=series").get_data(as_text=True)
        self.assertIn("2026-10-22 08:00:00 EDT · Montreal", series)
        self.assertIn("Sin registro de actualizaci", series)

    def test_montreal_dates_follow_daylight_saving_and_preserve_original_timestamp(self):
        store = self.app.config["CATALOG_STORE"]
        for timestamp, expected in (
            ("2026-01-15T02:00:00+00:00", "2026-01-14 21:00:00 EST"),
            ("2026-07-15T02:00:00+00:00", "2026-07-14 22:00:00 EDT"),
        ):
            with self.subTest(timestamp=timestamp):
                with store.connect() as db:
                    db.execute("INSERT OR REPLACE INTO sync_metadata VALUES (1, ?)", (timestamp,))
                page = self.client.get("/admin").get_data(as_text=True)
                self.assertIn(f"{expected} · Montreal", page)
                self.assertIn(f'datetime="{timestamp}"', page)
                self.assertEqual(store.maintenance_dates("movies")["catalog"], timestamp)

    def test_empty_database_does_not_invent_dates(self):
        self.assertEqual(self.app.config["CATALOG_STORE"].maintenance_dates("movies"), {
            "catalog": None, "platforms": None, "tmdb": None,
        })
        page = self.client.get("/admin").get_data(as_text=True)
        self.assertEqual(page.count("Sin registro de actualizaci"), 4)
        self.assertEqual(page.count('aria-valuenow="0"'), 2)

    def test_blocked_movies_access_is_in_administration(self):
        store = self.app.config["CATALOG_STORE"]
        store.replace(snapshot())
        store.set_movie_banned("10", True)
        page = self.client.get("/admin").get_data(as_text=True)
        link = re.search(r'<a [^>]*href="([^"]+)"[^>]*>Ver películas bloqueadas</a>', page)
        self.assertIsNotNone(link)
        url = unescape(link.group(1))
        self.assertEqual(parse_qs(urlsplit(url).query), {
            "banned": ["only"], "children": ["all"], "watched": ["all"],
        })
        html = self.client.get(url).get_data(as_text=True)
        self.assertIn("Películas bloqueadas", html)
        self.assertIn('aria-label="Desbloquear"', html)
        self.assertNotIn('id="banned-filter"', html)

    def test_coverage_percentage_counts_all_consulted_statuses(self):
        store = self.app.config["CATALOG_STORE"]
        store.replace(snapshot())
        for record_id, status in (("10", "matched"), ("11", "candidates"), ("12", "missing")):
            raw = store.detail("movies", record_id)["data"]
            store.save_tmdb("movies", record_id, "CA", fingerprint(raw), {"status": status})
        page = self.client.get("/admin").get_data(as_text=True)
        self.assertIn('aria-valuenow="75.0"', page)
        self.assertIn("75.0 %", page)
        self.assertIn('value="75.0" max="100"', page)
        self.assertNotIn('style="width:', page)

    def test_coverage_separates_movies_and_series_regardless_of_selected_tab(self):
        store = self.app.config["CATALOG_STORE"]
        store.replace(snapshot())
        for kind in ("movies", "series"):
            page = self.client.get(f"/admin?kind={kind}").get_data(as_text=True)
            for catalog_kind, label in (("movies", "Películas"), ("series", "Series")):
                link = re.search(rf'<th scope="row"><a href="([^"]+)">{label}</a></th>', page)
                self.assertIsNotNone(link)
                url = unescape(link.group(1))
                self.assertEqual(urlsplit(url).path, f"/{catalog_kind}")
                self.assertEqual(parse_qs(urlsplit(url).query), {"children": ["all"], "watched": ["all"]})
                self.assertEqual(self.client.get(url).status_code, 200)
            page = re.sub(r'<th scope="row"><a [^>]*>([^<]+)</a></th>', r'<th scope="row">\1</th>', page)
            page = re.sub(r'<a [^>]*>(\d+)</a>', r'\1', page)
            self.assertIn(
                '<tr data-coverage-kind="movies"><th scope="row">Películas</th>'
                '<td>4</td><td>0</td><td>0</td><td>0</td><td>0</td><td>4</td>',
                page,
            )
            self.assertIn(
                '<tr data-coverage-kind="series"><th scope="row">Series</th>'
                '<td>1</td><td>0</td><td>0</td><td>0</td><td>0</td><td>1</td>',
                page,
            )

    def test_application_keeps_last_success_after_failed_attempt(self):
        state = Path(self.temp.name) / "state"
        with patch.dict("os.environ", {"IPTV_UPDATE_STATE": str(state)}):
            app = create_app(Path(self.temp.name) / "catalog.db")
        app.config["UPDATE_ENABLED"] = True
        with patch("updater.time.time", return_value=1792756800):
            write_state(state, status="completed")
        write_state(state, status="running")
        write_state(state, status="failed")
        page = app.test_client().get("/admin").get_data(as_text=True)
        self.assertIn('datetime="2026-10-23T12:00:00+00:00"', page)
