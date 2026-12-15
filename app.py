import argparse
import json
import logging
import os
import platform
import re
import secrets
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
from flask import Flask, abort, flash, g, jsonify, redirect, render_template, request, send_file, session, url_for

from openapi import build_openapi_spec
from catalog import CatalogStore, KINDS, SORT_COLUMNS, CHILDREN_CATEGORIES, PROVIDER_ACCESS, MOVIE_ERAS, people_names, non_latin_title, youtube_trailer_url, valid_image, PERFORMANCE_TIMINGS
from xtream import CatalogError, XtreamClient
from tmdb import TMDBClient, TMDBError, TMDBRateLimitError, enrich, fingerprint, recommended_titles
from provider_logos import provider_icons
from tmdb_jobs import TMDBBatch
from semantic import SemanticEncoder, SemanticUnavailable
from semantic_jobs import SemanticIndexer
from recommender import PAGE_SIZE, PROMPT_EXAMPLES, Recommender, TitleLookup, looks_like_title
from platforms import ordered_platforms
from auth import configure_auth
from updater import read_state, write_state
from kids_categories import DEFAULT_KIDS_CATEGORIES, KIDS_CATEGORIES
from i18n import COOKIE as LANGUAGE_COOKIE, LANGUAGES, N_, _, current_language, date_format, error_message, js_catalog, js_version, translated


LABELS = {"movies": N_("Películas"), "series": N_("Series")}
DEFAULT_DB = Path(__file__).resolve().parent / "catalog.db"


def translated_state(state):
    """A background job's status for the browser: its messages were written without a request, in Spanish."""
    return {**state, **{key: translated(state[key]) for key in ("error", "message") if state.get(key)}}


def system_report(proc=Path("/proc")):
    """Server facts for the diagnostic console, read from /proc instead of running shell commands."""
    lines = [f"Python: {platform.python_version()} ({platform.machine()})", f"Núcleos: {os.cpu_count() or 'desconocido'}"]
    try:
        meminfo = {}
        for line in (proc / "meminfo").read_text().splitlines():
            key, _, value = line.partition(":")
            if value.strip().endswith("kB"):
                meminfo[key] = int(value.split()[0]) / 1024
        process = (proc / "self/status").read_text()
        rss = int(re.search(r"^VmRSS:\s+(\d+) kB", process, re.M)[1]) / 1024
    except (OSError, ValueError, TypeError):
        lines.append("Memoria del sistema: no disponible en este sistema")
    else:
        lines.append(f"Memoria: total {meminfo.get('MemTotal', 0):.0f} MiB, disponible {meminfo.get('MemAvailable', 0):.0f} MiB")
        lines.append(f"Swap: total {meminfo.get('SwapTotal', 0):.0f} MiB, libre {meminfo.get('SwapFree', 0):.0f} MiB")
        lines.append(f"Memoria actual de la aplicación: {rss:.0f} MiB")
    try:
        flags = next(line for line in (proc / "cpuinfo").read_text().splitlines() if line.startswith("flags"))
    except (OSError, StopIteration):
        lines.append("AVX2: no disponible en este sistema")
    else:
        lines.append(f"AVX2: {'sí' if 'avx2' in flags.split(':', 1)[1].split() else 'no'}")
    return lines


def create_app(db_path=None):
    app = Flask(__name__)
    app.logger.setLevel(logging.INFO)
    app.secret_key = secrets.token_hex(32)
    diagnostic_events = deque(maxlen=100)
    app.jinja_env.globals.update(_=_, current_language=current_language, LANGUAGES=LANGUAGES, i18n_version=js_version)

    @app.get("/language")
    def set_language():
        language = request.args.get("lang", "")
        target = request.args.get("next", "")
        if not target.startswith("/") or target.startswith("//") or "\\" in target or len(target) > 2000:
            target = url_for("listing", kind="movies")
        response = redirect(target, code=303)
        if language in LANGUAGES:
            response.set_cookie(LANGUAGE_COOKIE, language, max_age=31536000, httponly=True, samesite="Lax")
        return response

    @app.get("/i18n/<language>.js")
    def i18n_messages(language):
        if language not in LANGUAGES:
            abort(404)
        body = f'"use strict";\nwindow.pickfilmMessages = {json.dumps(js_catalog(language), ensure_ascii=False)};\n'
        response = app.response_class(body, mimetype="text/javascript")
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response

    @app.before_request
    def start_performance_measurement():
        g.performance_started = time.perf_counter()
        g.performance_id = secrets.token_hex(8)
        g.performance_timings = {}
        g.performance_token = PERFORMANCE_TIMINGS.set(g.performance_timings)

    configure_auth(app)
    store = CatalogStore(db_path or os.environ.get("IPTV_DB_PATH", DEFAULT_DB))
    app.config["CATALOG_STORE"] = store
    sync_lock = threading.Lock()
    sync_state = {"status": "idle"}
    encoder = SemanticEncoder()
    title_lookup = TitleLookup(lambda: app.config.get("TMDB_CLIENT_FACTORY", TMDBClient)(), app.logger)
    recommender = Recommender(store, encoder, title_lookup=title_lookup)
    app.config["RECOMMENDER"] = recommender
    semantic_indexer = SemanticIndexer(store, app.logger, encoder, on_finish=recommender.invalidate)
    app.config["SEMANTIC_INDEXER"] = semantic_indexer

    def index_changes():
        """After a sync or TMDB batch: encode only new or changed titles, once the index exists."""
        recommender.invalidate()
        try:
            semantic_indexer.start(automatic=True)
        except Exception:
            app.logger.exception("No se pudo iniciar la indexación IA automática.")

    tmdb_batch = TMDBBatch(store, app.logger, on_finish=index_changes)
    app.config["TMDB_BATCH"] = tmdb_batch
    update_directory = os.environ.get("IPTV_UPDATE_STATE")
    app.config["UPDATE_ENABLED"] = bool(update_directory and app.config["AUTH_ENABLED"])
    update_lock = threading.RLock()

    def update_status():
        try:
            return read_state(Path(update_directory))
        except (OSError, ValueError):
            app.logger.error("No se pudo leer el estado de actualización.")
            abort(503, description=_("No se pudo consultar la actualización."))

    @app.after_request
    def report_performance(response):
        if "performance_started" not in g:
            return response
        elapsed = (time.perf_counter() - g.performance_started) * 1000
        timings = {**g.performance_timings, "total": elapsed}
        if request.endpoint != "static":
            diagnostic_events.append({
                "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "endpoint": request.endpoint or "unknown",
                "method": request.method,
                "status": response.status_code,
                "duration_ms": round(elapsed, 1),
            })
        response.headers["Server-Timing"] = ", ".join(
            f"{name};dur={duration:.1f}" for name, duration in timings.items()
        )
        response.headers["X-Request-ID"] = g.performance_id
        if request.endpoint not in {"static", "health"}:
            log = app.logger.warning if elapsed >= 1000 else app.logger.info
            log("performance request_id=%s endpoint=%s method=%s status=%s %s",
                g.performance_id, request.endpoint, request.method, response.status_code,
                " ".join(f"{name}_ms={duration:.1f}" for name, duration in timings.items()))
        return response

    @app.teardown_request
    def clear_performance_measurement(error):
        token = g.pop("performance_token", None)
        if token is not None:
            PERFORMANCE_TIMINGS.reset(token)

    @app.before_request
    def pause_writes_during_update():
        if app.config["UPDATE_ENABLED"] and request.method == "POST":
            update_lock.acquire()
            g.update_locked = True
        if app.config["UPDATE_ENABLED"] and request.endpoint not in {"application_update", "static", "login"}:
            if update_status()["status"] == "running":
                response = jsonify(error=_("Actualización en curso. Espera a que termine."))
                response.headers["Retry-After"] = "3"
                return response, 503

    @app.teardown_request
    def release_update_lock(error):
        if g.pop("update_locked", False):
            update_lock.release()

    @app.route("/api/application-update", methods=["GET", "POST"])
    def application_update():
        if not app.config["UPDATE_ENABLED"]:
            abort(404)
        if request.method == "GET":
            return jsonify(translated_state(update_status()))
        check_sync_csrf()
        with update_lock, sync_lock:
            if update_status()["status"] == "running":
                return jsonify(error=_("Ya hay una actualización en curso.")), 409
            if sync_state["status"] == "running" or tmdb_batch.status()["status"] == "running" \
                    or semantic_indexer.status()["status"] == "running":
                return jsonify(error=_("Espera a que terminen los procesos en curso antes de actualizar.")), 409
            directory = Path(update_directory)
            try:
                write_state(directory, status="running", message=N_("Iniciando actualización."))
                (directory / "request").write_text(secrets.token_hex(16))
            except OSError:
                app.logger.error("No se pudo iniciar el servicio de actualización.")
                write_state(directory, status="failed", message=N_("No se pudo iniciar la actualización."))
                return jsonify(error=_("No se pudo iniciar la actualización. Revisa el servicio de Oracle.")), 503
        return jsonify(status="running", message=_("Actualizando aplicación.")), 202

    def check_sync_csrf():
        token = request.form.get("csrf", "")
        expected = session.get("sync_csrf")
        if not expected or not token.isascii() or not secrets.compare_digest(token, expected):
            abort(400, description=_("La sesión ha caducado. Recarga la página."))

    @app.route("/api/tmdb/batch", methods=["GET", "POST"])
    def tmdb_batch_job():
        if request.method == "GET":
            return jsonify(translated_state(tmdb_batch.status()))
        check_sync_csrf()
        action = request.form.get("action", "start")
        if action == "cancel":
            return jsonify(translated_state(tmdb_batch.cancel()))
        kind = request.form.get("kind")
        limit = request.form.get("limit", "50")
        if action not in {"start", "directory"} or kind not in {"movies", "series"}:
            abort(400, description=_("Proceso TMDB inválido."))
        if not limit.isascii() or not limit.isdecimal() or len(limit) > 3 or not 1 <= int(limit) <= 500:
            abort(400, description=_("El lote debe contener entre 1 y 500 títulos."))
        try:
            started = tmdb_batch.start(
                kind, int(limit) if action == "start" else 0,
                app.config.get("TMDB_CLIENT_FACTORY", TMDBClient),
            )
        except TMDBError as exc:
            return jsonify(error=translated(error_message(exc))), 500
        if not started:
            return jsonify(error=_("Ya hay un proceso TMDB en curso.")), 409
        return jsonify(status="running"), 202

    @app.context_processor
    def sync_controls():
        if "sync_csrf" not in session:
            session["sync_csrf"] = secrets.token_hex(32)
        return {"sync_csrf": session["sync_csrf"]}

    def run_sync():
        try:
            client = app.config.get("XTREAM_CLIENT_FACTORY", XtreamClient.from_env)()
            try:
                totals = store.sync(client)
            finally:
                client.close()
            result = {
                "status": "completed", "totals": totals,
                "changes": store.sync_report, "duplicates": store.duplicates,
            }
        except (CatalogError, sqlite3.Error, OSError) as exc:
            message = error_message(exc) if isinstance(exc, CatalogError) else N_(
                "No se pudo guardar el catálogo. Revisa el almacenamiento y los permisos.")
            app.logger.warning("Sincronización web fallida: %s", message)
            result = {"status": "failed", "error": message}
        except Exception:
            # Do not expose unexpected exception text, which may contain provider credentials.
            app.logger.error("Error inesperado durante la sincronización web.")
            result = {"status": "failed", "error": N_("Error inesperado durante la sincronización. Consulta el registro del servidor.")}
        with sync_lock:
            sync_state.clear()
            sync_state.update(result)
        if result["status"] == "completed":
            index_changes()

    @app.route("/api/semantic/index", methods=["GET", "POST"])
    def semantic_index_job():
        encoder = semantic_indexer.encoder
        if request.method == "GET":
            state = {**translated_state(semantic_indexer.status()), "reason": translated(encoder.unavailable_reason()),
                     "installed": encoder.installed_reason() is None}
            if request.args.get("coverage") == "1":
                try:
                    state["coverage"] = store.semantic_coverage(encoder.model_id)
                except SemanticUnavailable:
                    state["coverage"] = None
            return jsonify(state)
        check_sync_csrf()
        action = request.form.get("action", "start")
        if action == "cancel":
            return jsonify(translated_state(semantic_indexer.cancel()))
        if action != "start":
            abort(400, description=_("Acción de indexación inválida."))
        reason = encoder.installed_reason()
        if reason:
            return jsonify(error=translated(reason)), 503
        if not semantic_indexer.start():
            return jsonify(error=_("Ya hay una indexación en curso.")), 409
        return jsonify(status="running"), 202

    @app.route("/api/sync", methods=["GET", "POST"])
    def catalog_sync():
        if request.method == "POST":
            check_sync_csrf()
            with sync_lock:
                if sync_state["status"] == "running":
                    return jsonify(error=_("Ya hay una sincronización en curso.")), 409
                sync_state.clear()
                sync_state.update(status="running")
                try:
                    threading.Thread(target=run_sync, name="catalog-sync", daemon=True).start()
                except RuntimeError:
                    sync_state.update(status="failed", error=N_("No se pudo iniciar la sincronización."))
                    app.logger.error("No se pudo iniciar el hilo de sincronización web.")
                    return jsonify(translated_state(sync_state)), 500
            return jsonify(status="running"), 202
        with sync_lock:
            return jsonify(translated_state(sync_state))

    def presentation():
        view = request.args.get("view", "table" if request.endpoint == "catalog_api" else "cards")
        if view not in {"table", "cards"}:
            abort(400, description=_("Vista inválida."))
        return view if request.endpoint == "catalog_api" else "cards"

    def card_provider_icons(result):
        groups = {
            item["id"]: item["matched_services"] for item in result["items"]
            if item.get("matched_services")
        }
        if groups:
            icons = provider_icons(groups)
            for item in result["items"]:
                item["service_icons"] = icons.get(item["id"], [])

    def page_number(key="page"):
        value = request.args.get(key, "1")
        if not value.isascii() or not value.isdecimal() or len(value) > 9 or int(value) < 1:
            abort(400, description=_("Página inválida."))
        return int(value)

    def page_links(result, endpoint, values, key="page"):
        if "page" not in result:
            return []
        numbers = sorted({1, result["pages"], *range(max(1, result["page"] - 2), min(result["pages"], result["page"] + 2) + 1)})
        links = []
        for label, number in [(_("Anterior"), result["page"] - 1), *[(str(n), n) for n in numbers], (_("Siguiente"), result["page"] + 1)]:
            links.append({
                "label": label, "current": label == str(result["page"]),
                "url": url_for(endpoint, **{**values, key: number}) if 1 <= number <= result["pages"] else None,
            })
        return links

    def parameters():
        children = request.args.getlist("children")
        children = children[-1] if children else request.cookies.get("children_visibility", "exclude")
        if children not in {"all", "only", "exclude"}:
            abort(400, description=_("Filtro infantil inválido."))
        foreign = request.args.get("foreign", "0")
        if foreign not in {"0", "1"}:
            abort(400, description=_("El catálogo debe indicarse con foreign=0 o foreign=1."))
        sort = request.args.get("sort", "desc")
        sort_by = request.args.get("sort_by", "votes")
        if "ordering" in request.args:
            sort_by, separator, sort = request.args["ordering"].rpartition(":")
            if not separator or sort not in {"asc", "desc"}:
                abort(400, description=_("Ordenamiento inválido."))
        if sort_by not in SORT_COLUMNS:
            abort(400, description=_("Columna de ordenamiento inválida."))
        q = request.args.get("q", "").strip()
        actor = request.args.get("actor", "").strip()
        director = request.args.get("director", "").strip()
        categories = list(dict.fromkeys(value.strip() for value in request.args.getlist("category") if value.strip()))
        genres = list(dict.fromkeys(value.strip() for value in request.args.getlist("genre") if value.strip()))
        providers = list(dict.fromkeys(value.strip() for value in request.args.getlist("provider") if value.strip()))
        mine = request.args.getlist("my_services")
        mine = mine[-1] if mine else "0"
        access = request.args.get("access", "flatrate")
        if len(providers) > 100 or any(len(value) > 200 for value in providers) or mine not in {"0", "1", "2"} or access not in PROVIDER_ACCESS:
            abort(400, description=_("Filtro de plataformas inválido (hasta 100 plataformas de 200 caracteres)."))
        kind = (request.view_args or {}).get("kind")
        eras = list(dict.fromkeys(request.args.getlist("era")))
        if any(value not in MOVIE_ERAS for value in eras) or (eras and kind not in {None, "movies"}):
            abort(400, description=_("Época de películas inválida."))
        watched = request.args.get("watched", "all")
        banned = request.args.get("banned", "hide")
        if banned not in {"hide", "only"}:
            abort(400, description=_("Filtro de títulos bloqueados inválido."))
        if watched not in {"all", "seen", "unseen"}:
            abort(400, description=_("Filtro de títulos vistos inválido."))
        if len(categories) > 100 or len(genres) > 100 or any(len(value) > 200 for value in categories + genres):
            abort(400, description=_("Selecciona hasta 100 categorías y géneros de hasta 200 caracteres."))
        if children == "exclude" and request.endpoint in {"listing", "catalog_api"}:
            kind = request.view_args["kind"]
            if kind in KINDS:
                child_names = {name.casefold() for name in CHILDREN_CATEGORIES[kind]}
                child_ids = {
                    item["category_id"] for item in store.categories(kind)
                    if item["category_name"].casefold() in child_names
                }
                categories = [value for value in categories if value not in child_ids]
        if len(actor) > 200 or len(director) > 200:
            abort(400, description=_("Actor y director admiten hasta 200 caracteres."))
        if sort not in {"asc", "desc"} or len(q) > 200:
            abort(400, description=_("Filtros inválidos: orden asc/desc y búsqueda hasta 200 caracteres."))
        values = dict(
            q=q, actor=actor, director=director, category=categories if len(categories) > 1 else (categories[0] if categories else None),
            genre=genres,
            sort=sort, sort_by=sort_by, foreign=int(foreign), children=children,
        )
        # Preserve the API's default response and existing unfiltered URL shapes.
        if providers or mine != "0" or "access" in request.args:
            values.update(provider=ordered_platforms(providers), my_services=int(mine), access=access)
        if kind in KINDS or "watched" in request.args:
            values["watched"] = watched
        if "banned" in request.args:
            values["banned"] = banned
        if eras:
            values["era"] = eras
        kids_categories = list(dict.fromkeys(request.args.getlist("kids_category")))
        if kids_categories:
            if any(value not in KIDS_CATEGORIES for value in kids_categories) or (
                children != "only" and request.endpoint != "kids_listing"
            ):
                abort(400, description=_("Categoría personal infantil inválida."))
            values["kids_category"] = kids_categories
        elif children == "only" or request.endpoint == "kids_listing":
            values["kids_category"] = list(DEFAULT_KIDS_CATEGORIES)
        if "watchlist" in request.args:
            if request.args["watchlist"] not in {"0", "1"}:
                abort(400, description=_("Filtro de lista inválido."))
            values["watchlist"] = int(request.args["watchlist"])
        return values

    @app.post("/catalog/<kind>/<record_id>/kids-categories")
    def title_kids_categories(kind, record_id):
        if kind not in KINDS:
            abort(404)
        check_sync_csrf()
        action = request.form.get("action", "save")
        if action not in {"save", "move"}:
            abort(400, description=_("Acción de contenido infantil inválida."))
        if action == "move":
            category = request.form.get("kids_target")
            if category not in KIDS_CATEGORIES:
                abort(400, description=_("Selecciona una categoría de Niños."))
            current = store.kids_categories(kind, record_id)
            if current is None:
                abort(404, description=_("El título no existe en el catálogo local."))
            modes = {item["id"]: item["mode"] for item in current}
            modes[category] = "include"
        else:
            modes = {key: request.form.get(key) for key in KIDS_CATEGORIES}
        if any(value not in {"auto", "include", "exclude"} for value in modes.values()):
            abort(400, description=_("Selecciona Automático, Incluir o Excluir para cada categoría."))
        filters = parameters()
        filters.update(view=presentation(), page=page_number())
        if not store.set_kids_categories(kind, record_id, modes):
            abort(404, description=_("El título no existe en el catálogo local."))
        flash(_("Título pasado a contenido infantil.") if action == "move" else _("Categorías guardadas."), "kids")
        return redirect(url_for("detail", kind=kind, id=record_id, **filters), code=303)

    @app.post("/catalog/<kind>/<record_id>/watchlist")
    def title_watchlist(kind, record_id):
        check_sync_csrf()
        value = request.form.get("watchlist")
        if kind not in KINDS:
            abort(404)
        if value not in {"0", "1"}:
            abort(400, description=_("Estado de lista inválido."))
        if not store.set_watchlisted(kind, record_id, value == "1"):
            abort(404, description=_("El título no existe en el catálogo local."))
        if request.accept_mimetypes.best == "application/json":
            return jsonify(id=record_id, watchlist=value == "1")
        return redirect(url_for("detail", kind=kind, id=record_id), code=303)

    @app.post("/catalog/<kind>/<record_id>/banned")
    def title_banned(kind, record_id):
        if kind not in KINDS:
            abort(404)
        check_sync_csrf()
        value = request.form.get("banned")
        if value not in {"0", "1"}:
            abort(400, description=_("Estado de título bloqueado inválido."))
        filters = parameters()
        if not store.set_banned(kind, record_id, value == "1"):
            abort(404, description=_("El título no existe en el catálogo local."))
        if request.accept_mimetypes.best == "application/json":
            return jsonify(id=record_id, banned=value == "1")
        return redirect(url_for("detail", kind=kind, id=record_id, **filters), code=303)

    @app.post("/catalog/movies/<record_id>/watched", defaults={"kind": "movies"})
    @app.post("/catalog/series/<record_id>/watched", defaults={"kind": "series"})
    def title_watched(kind, record_id):
        if kind not in KINDS:
            abort(404)
        check_sync_csrf()
        value = request.form.get("watched")
        if value not in {"0", "1"}:
            abort(400, description=_("Estado de título visto inválido."))
        filters = parameters()
        if not store.set_watched(kind, record_id, value == "1"):
            abort(404, description=_("El título no existe en el catálogo local."))
        if request.accept_mimetypes.best == "application/json":
            return jsonify(id=record_id, watched=value == "1")
        return redirect(url_for("detail", kind=kind, id=record_id, **filters), code=303)

    @app.get("/")
    def index():
        return redirect(url_for("listing", kind="movies"))

    @app.get("/health")
    def health():
        """Liveness probe for Docker and deployments: answers without login or database work.
        The image's commit lets a deployment check which version actually answers."""
        version = os.environ.get("PICKFILM_VERSION")
        response = jsonify(status="ok", **({"version": version} if version else {}))
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/dashboard")
    def dashboard():
        return redirect(url_for("listing", kind="movies"))

    @app.get("/admin")
    def administration():
        kind = request.args.get("kind", "movies")
        if kind not in {"movies", "series"}:
            abort(400, description=_("Catálogo TMDB inválido."))
        dates = store.maintenance_dates(kind)
        dates["application"] = None
        if app.config["UPDATE_ENABLED"]:
            state = update_status()
            timestamp = state.get("last_success_at")
            if not timestamp and state.get("status") == "completed":
                timestamp = state.get("updated_at")
            if timestamp:
                dates["application"] = datetime.fromtimestamp(timestamp, timezone.utc).isoformat(timespec="seconds")
        return render_template(
            "admin.html", labels=LABELS, active="admin", kind=kind,
            coverages={value: store.tmdb_coverage(value) for value in ("movies", "series")},
            movie_title_count=store.movie_title_count(),
            series_title_count=store.title_count("series"),
            maintenance_dates=dates,
            maintenance_dates_display={
                key: datetime.fromisoformat(value).astimezone(ZoneInfo("America/Toronto")).strftime("%Y-%m-%d %H:%M:%S %Z")
                for key, value in dates.items() if value
            },
            sync_summary=store.last_sync_summary(),
        )

    @app.post("/api/admin/console")
    def admin_console():
        check_sync_csrf()
        command = request.form.get("command", "").strip().casefold()
        if len(command) > 40:
            abort(400, description="Comando no permitido.")
        if command == "help":
            output = "Comandos disponibles: help, status, resources, system, requests"
        elif command == "status":
            lines = ["Aplicación: disponible"]
            try:
                with store.connect() as db:
                    db.execute("SELECT 1").fetchone()
                    totals = {
                        kind: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                        for kind, (table, _, _) in KINDS.items()
                    }
                lines.append("Base de datos: disponible")
                lines.extend(f"Registros de {kind}: {count}" for kind, count in totals.items())
            except sqlite3.Error:
                lines.append("Base de datos: error de acceso")
            lines.append(f"Sincronización: {sync_state['status']}")
            lines.append(f"Lote TMDB: {tmdb_batch.status().get('status', 'desconocido')}")
            if app.config["UPDATE_ENABLED"]:
                try:
                    lines.append(f"Actualización: {read_state(Path(update_directory)).get('status', 'desconocido')}")
                except (OSError, ValueError):
                    lines.append("Actualización: estado no disponible")
            else:
                lines.append("Actualización: no configurada")
            output = "\n".join(lines)
        elif command == "resources":
            free_gb = shutil.disk_usage(store.path.parent).free / (1024 ** 3)
            try:
                import resource  # Only available on POSIX; Windows must still start the app.
            except ImportError:
                memory = "Memoria máxima del proceso: no disponible en este sistema"
            else:
                peak_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                peak_mb = peak_rss / (1024 * 1024 if sys.platform == "darwin" else 1024)
                memory = f"Memoria máxima del proceso: {peak_mb:.1f} MB (desde que inició)"
            output = f"{memory}\nEspacio libre en disco: {free_gb:.2f} GB"
        elif command == "system":
            output = "\n".join(system_report())
        elif command == "requests":
            events = list(diagnostic_events)[-20:]
            output = "\n".join(
                f"{item['time']} {item['method']} {item['endpoint']} "
                f"{item['status']} {item['duration_ms']:.1f} ms"
                for item in events
            ) or "No hay eventos desde el inicio del proceso."
        else:
            abort(400, description="Comando no permitido. Escribe help para ver los comandos disponibles.")
        return jsonify(command=command, output=output)

    @app.post("/api/admin/catalog-backup")
    def catalog_backup_download():
        check_sync_csrf()
        file_descriptor, backup_path = tempfile.mkstemp(prefix="jaimetv-catalog-", suffix=".sqlite3")
        os.close(file_descriptor)
        source = None
        destination = None
        try:
            source = sqlite3.connect(store.path, timeout=30)
            destination = sqlite3.connect(backup_path)
            source.backup(destination)
            destination.close()
            destination = None
            source.close()
            source = None
            filename = f"jaimetv-catalog-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.sqlite3"
            response = send_file(
                backup_path,
                mimetype="application/vnd.sqlite3",
                as_attachment=True,
                download_name=filename,
                conditional=False,
            )
            response.headers["Cache-Control"] = "no-store"
            response.call_on_close(lambda: Path(backup_path).unlink(missing_ok=True))
            return response
        except (OSError, sqlite3.Error):
            if source is not None:
                source.close()
            if destination is not None:
                destination.close()
            Path(backup_path).unlink(missing_ok=True)
            app.logger.error("No se pudo crear la copia local del catálogo SQLite.")
            abort(503, description=_("No se pudo crear la copia de la base de datos."))

    @app.get("/api/docs")
    def api_docs():
        session.setdefault("tmdb_csrf", secrets.token_urlsafe(32))
        return render_template("api_docs.html", labels=LABELS, active="admin")

    @app.get("/api/openapi.json")
    def openapi_spec():
        return jsonify(build_openapi_spec())

    def pick_cards(found):
        """Catalog cards for the recommender's titles, in its order. Logos are grouped per kind because
        a movie and a series can share a record id."""
        cards = {}
        for kind in KINDS:
            ids = [item["record_id"] for item in found if item["kind"] == kind]
            if ids:
                group = {"items": store.cards(kind, ids)}
                card_provider_icons(group)
                cards.update({(kind, card["id"]): {**card, "kind": kind} for card in group["items"]})
        return [cards[key] for key in ((item["kind"], item["record_id"]) for item in found) if key in cards]

    @app.get("/pick")
    def pick():
        prompt = " ".join(request.args.get("q", "").split())
        mode = request.args.get("mode", "auto")
        if mode not in {"auto", "ai", "search"} or len(prompt) > 300:
            abort(400, description=_("Petición inválida: escribe hasta 300 caracteres."))
        page = page_number()
        started = time.perf_counter()
        context = {"prompt": prompt, "mode_used": None, "message": None}
        logged = {"total": 0, "results": [], "error": None}
        use_search = bool(prompt) and (mode == "search" or (
            mode == "auto" and looks_like_title(prompt, recommender.parse(prompt))))
        if use_search:
            classic = {kind: store.query(kind, q=prompt, sort="desc", sort_by="votes", page=1, watched="all")
                       for kind in KINDS}
            if mode == "auto" and not any(found["total"] for found in classic.values()):
                use_search = False
                context["message"] = _("No encontré títulos, actores ni directores con «{prompt}»; esto es lo que propone la IA.",
                                       prompt=prompt)
            else:
                for found in classic.values():
                    found["items"] = found["items"][:PAGE_SIZE]
                    card_provider_icons(found)
                context.update(mode_used="search", classic=classic)
                logged.update(total=sum(found["total"] for found in classic.values()), results=[
                    [kind, item["id"], None, None] for kind, found in classic.items() for item in found["items"]])
        if prompt and not use_search:
            try:
                found = recommender.recommend(prompt, page)
            except SemanticUnavailable as exc:
                context["message"] = translated(error_message(exc))
                logged["error"] = str(exc)
            else:
                filters = found["filters"]
                logged.update(total=found["total"], order_used=found["order"], results=[
                    [item["kind"], item["record_id"], item["tmdb_id"], round(item["score"], 4)] for item in found["items"]
                ], filters={
                    "kinds": list(filters.kinds), "genres": filters.genres, "excluded_genres": filters.excluded_genres,
                    "themes": filters.themes, "providers": filters.providers, "unknown_providers": filters.unknown_providers,
                    "year_min": filters.year_min, "year_max": filters.year_max, "runtime_min": filters.runtime_min,
                    "runtime_max": filters.runtime_max, "reference": filters.reference, "unseen": filters.unseen,
                    "kids": filters.kids, "setting": filters.setting, "free_text": filters.free_text, "notes": len(found["notes"]),
                })
                result = {"items": pick_cards(found["items"]), "total": found["total"],
                          "page": found["page"], "pages": found["pages"]}
                context.update(
                    mode_used="ai", result=result, understood=found["understood"], notes=found["notes"],
                    order=found["order"], pagination=page_links(result, "pick", {"q": prompt, "mode": mode}),
                )
        if prompt:
            try:
                store.log_pick(prompt, context["mode_used"] or "ai", page, current_language(),
                               duration_ms=(time.perf_counter() - started) * 1000, **logged)
            except (sqlite3.Error, OSError):
                # Monitoring data must never cost the user their answer.
                app.logger.warning("No se pudo registrar la petición de Pick film with AI.", exc_info=True)
        return render_template("pick.html", active="pick", labels=LABELS, examples=PROMPT_EXAMPLES, **context)

    @app.get("/movies", defaults={"kind": "movies"})
    @app.get("/series", defaults={"kind": "series"})
    @app.get("/kids/<kind>", endpoint="kids_listing")
    def listing(kind):
        if kind not in KINDS:
            abort(404)
        filters = parameters()
        kids = request.endpoint == "kids_listing"
        if kids:
            filters.update(children="only", foreign=0)
        elif filters["children"] == "only":
            return redirect(url_for("kids_listing", kind=kind, **filters))
        view = presentation()
        shell = request.args.get("shell") == "1" and view == "cards" and not request.args.getlist("genre")
        if shell:
            result, genres = {}, []
            filters.update(view=view, page=page_number())
        else:
            result = store.query(kind, **filters, page=page_number(), include_genres=True)
            filters["genre"] = result.pop("selected_genres")
            genres = result.pop("available_genres")
            card_provider_icons(result)
            filters.update(view=view, page=result.get("page", 1))
        foreign = bool(filters["foreign"])
        categories = []
        if kids:
            categories = [item for item in categories if item["category_name"].casefold() in {
                name.casefold() for name in CHILDREN_CATEGORIES[kind]
            }]
        return render_template(
            "catalog.html", kind=kind,
            title=_("Niños · {kind}", kind=_(LABELS[kind])) if kids else (
                _("Otros alfabetos · {kind}", kind=_(LABELS[kind])) if foreign else _(LABELS[kind])),
            active="kids" if kids else ("foreign" if foreign else kind),
            kids=kids, listing_endpoint="kids_listing" if kids else "listing", shell=shell,
            labels=LABELS, categories=categories, filters=filters, result=result,
            children_category_ids={
                item["category_id"] for item in categories
                if item["category_name"].casefold() in {name.casefold() for name in CHILDREN_CATEGORIES[kind]}
            },
            genres=genres, movie_eras=MOVIE_ERAS, kids_categories=KIDS_CATEGORIES,
            streaming_choices=provider_icons({"choices": ["Netflix", "Amazon Prime Video"]})["choices"],
            selected_categories=filters["category"] if isinstance(filters["category"], list) else ([filters["category"]] if filters["category"] else []),
            pagination=page_links(result, "kids_listing" if kids else "listing", dict(kind=kind, **filters)),
        )

    @app.get("/catalog/<kind>/detail")
    def detail(kind):
        if kind not in KINDS:
            abort(404)
        record = store.detail(kind, request.args.get("id", ""))
        if record is None:
            abort(404, description=_("El registro no existe en el catálogo local."))
        filters = parameters()
        filters["view"] = presentation()
        filters["page"] = page_number()
        if kind in {"movies", "series"}:
            session.setdefault("tmdb_csrf", secrets.token_urlsafe(32))
        filters["foreign"] = int(non_latin_title(record["name"]))
        display_data = {
            key: value for key, value in record["data"].items()
            if key not in {"stream_icon", "cover", "backdrop_path"}
            and not (key == "stream_type" and kind in {"movies", "series"})
            and value is not None
            and not (isinstance(value, str) and not value.strip())
            and not (isinstance(value, (list, dict)) and not value)
        }
        name = str(display_data.pop("name", "")).strip()
        title = str(display_data.pop("title", "")).strip()
        if record.get("version_count", 1) <= 1:
            record["name"] = name or title or _("Sin título")

        def comparable_title(value):
            without_year = re.sub(r"\s*\(\d{4}\)\s*$", "", value)
            return " ".join(without_year.split()).casefold()

        if name and title and comparable_title(name) != comparable_title(title):
            display_data["alternative_title"] = title
        trailer_url = youtube_trailer_url(display_data.get("youtube_trailer"))
        for key in ("rating", "rating_5based"):
            display_data.pop(key, None)
        premiere = []
        for key in ("year", "release_date", "releaseDate"):
            if key not in display_data:
                continue
            value = str(display_data.pop(key)).strip()
            if key != "year":
                try:
                    value = datetime.strptime(value, "%Y-%m-%d").strftime(date_format())
                except ValueError:
                    pass
            if value not in premiere:
                premiere.append(value)
        if premiere:
            display_data["premiere"] = " · ".join(premiere)
        category_names = {
            str(category["category_id"]): category["category_name"]
            for category in store.categories(kind)
        }

        def category_name(category_id):
            return category_names.get(str(category_id)) or _("Categoría desconocida (ID {id})", id=category_id)

        category_links = {}
        if "category_id" in display_data:
            category_id = display_data.pop("category_id")
            display_data["category_name"] = category_name(category_id)
            category_links["category_name"] = [(str(category_id), category_name(category_id))]
        if "category_ids" in display_data:
            ids = display_data.pop("category_ids")
            if not isinstance(ids, list):
                ids = [ids]
            ids = list(dict.fromkeys(str(value) for value in ids))
            display_data["category_names"] = [category_name(value) for value in ids]
            category_links["category_names"] = [(value, category_name(value)) for value in ids]
            if category_links["category_names"] == category_links.get("category_name"):
                del display_data["category_names"]
                del category_links["category_names"]
        for key in ("added", "modified", "last_modified"):
            if key not in display_data:
                continue
            value = display_data[key]
            try:
                if isinstance(value, bool) or not isinstance(value, (str, int, float)):
                    raise ValueError("Timestamp inválido")
                date = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=float(value))
                display_data[key] = date.strftime(date_format())
            except (ValueError, OverflowError):
                display_data[key] = _("Fecha no válida: {value}", value=value)
        people = {
            key: people_names(display_data[key])
            for key in ("cast", "director") if key in display_data
        }
        ordered_keys = list(display_data)
        if "genre" in ordered_keys:
            category_keys = [key for key in ("category_name", "category_names") if key in ordered_keys]
            ordered_keys = [key for key in ordered_keys if key not in category_keys]
            position = ordered_keys.index("genre") + 1
            ordered_keys[position:position] = category_keys
        fields = [
            (key, value if isinstance(value := display_data[key], str) else json.dumps(value, ensure_ascii=False, indent=2))
            for key in ordered_keys
            if key not in {"num", "stream_id", "series_id", "container_extension", "added"}
        ]
        image_url = valid_image(record["data"].get("stream_icon")) or valid_image(record["data"].get("cover"))
        backdrops = record["data"].get("backdrop_path", []) if kind == "series" else []
        if isinstance(backdrops, str):
            backdrops = [backdrops]
        if not isinstance(backdrops, list):
            backdrops = []
        backdrop_urls = []
        for candidate in backdrops:
            url = valid_image(candidate)
            if url and url != image_url and url not in backdrop_urls:
                backdrop_urls.append(url)
        response = app.make_response(render_template(
            "detail.html", record=record, fields=fields, trailer_url=trailer_url, people=people, category_links=category_links, kind=kind, image_url=image_url, backdrop_urls=backdrop_urls, filters=filters,
            content_metadata=store.tmdb_cached(kind, request.args.get("id", ""), "CA", fingerprint(record["data"])) if kind in {"movies", "series"} else None,
            kids_categories=store.kids_categories(kind, request.args.get("id", "")),
            back_url=(
                url_for("person_results", name=request.args["person"], view=filters["view"],
                        movies_page=page_number("movies_page"), series_page=page_number("series_page"))
                if request.args.get("person") else
                url_for("kids_listing" if filters["children"] == "only" else "listing", kind=kind, **filters)
            ),
            category_endpoint="kids_listing" if filters["children"] == "only" else "listing",
            labels=LABELS, active="kids" if filters["children"] == "only" else ("foreign" if filters["foreign"] else kind),
            category_foreign=int(non_latin_title(record["name"])),
        ))
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/people")
    def person_results():
        name = request.args.get("name", "").strip()
        if not name or len(name) > 200:
            abort(400, description=_("El nombre debe tener entre 1 y 200 caracteres."))
        results = {}
        view = presentation()
        pages = {f"{kind}_page": page_number(f"{kind}_page") for kind in ("movies", "series")}
        for kind in ("movies", "series"):
            results[kind] = store.query(kind, person=name, sort_by="rating", sort="desc", page=pages.get(f"{kind}_page"))
            pages[f"{kind}_page"] = results[kind]["page"]
        pagination = {
            kind: page_links(result, "person_results", dict(name=name, view=view, **pages), f"{kind}_page")
            for kind, result in results.items()
        }
        return render_template("people.html", name=name, results=results, labels=LABELS,
                               view=view, pagination=pagination, people_pages=pages)

    @app.route("/api/tmdb/<kind>/<record_id>", methods=["GET", "POST"])
    def tmdb_enrichment(kind, record_id):
        if kind not in {"movies", "series"} or store.detail(kind, record_id) is None:
            abort(404, description=_("La ficha no existe o no admite TMDB."))
        selected = None
        manual_id = None
        if request.method == "POST":
            token = request.form.get("csrf", "")
            expected = session.get("tmdb_csrf")
            if not expected or not token.isascii() or not secrets.compare_digest(token, expected):
                abort(400, description=_("La sesión ha caducado. Recarga la ficha."))
            if request.form.get("selected"):
                try:
                    selected = int(request.form["selected"])
                except ValueError:
                    abort(400, description=_("Candidato inválido."))
            if "manual_tmdb" in request.form:
                value = request.form["manual_tmdb"].strip()
                media = "movie" if kind == "movies" else "tv"
                match = re.fullmatch(
                    rf"https://(?:www\.)?themoviedb\.org/{media}/([1-9][0-9]*)(?:-[^/?#\s]+)?/?(?:[?#][^\s]*)?",
                    value,
                )
                identifier = match.group(1) if match else value
                if selected is not None or not re.fullmatch(r"[1-9][0-9]{0,14}", identifier):
                    abort(400, description=_("Introduce un ID positivo o un enlace TMDB del mismo tipo de ficha."))
                manual_id = int(identifier)
        try:
            data = enrich(
                store, kind, record_id,
                client_factory=app.config.get("TMDB_CLIENT_FACTORY", TMDBClient),
                refresh=request.method == "POST", selected=selected, manual_id=manual_id,
            )
        except TMDBError as exc:
            app.logger.warning("No se pudo enriquecer la ficha con TMDB: %s", exc)
            if isinstance(exc, TMDBRateLimitError):
                response = jsonify(error=translated(error_message(exc)))
                response.headers["Retry-After"] = str(exc.retry_after)
                return response, 429
            return jsonify(error=translated(error_message(exc))), 502
        trailer = data.get("trailer_url")
        trailer_match = re.fullmatch(r"https://www\.youtube\.com/watch\?v=([A-Za-z0-9_-]{11})", trailer) if isinstance(trailer, str) else None
        return jsonify(status=data.get("status"), content_labels=render_template("content_labels.html", tmdb=data), html=render_template(
            "tmdb.html", tmdb=data, provider_icons=provider_icons(data.get("providers", {})),
            trailer_id=trailer_match.group(1) if trailer_match else None,
        ))

    @app.get("/api/tmdb/<kind>/<record_id>/recommendations")
    def tmdb_recommendations(kind, record_id):
        if kind not in KINDS or store.detail(kind, record_id) is None:
            abort(404, description=_("La ficha no existe."))
        try:
            items = recommended_titles(
                store, kind, record_id,
                client_factory=app.config.get("TMDB_CLIENT_FACTORY", TMDBClient),
            )
        except TMDBError as exc:
            app.logger.warning("No se pudieron consultar recomendaciones TMDB: %s", exc)
            response = jsonify(error=translated(error_message(exc)))
            if isinstance(exc, TMDBRateLimitError):
                response.headers["Retry-After"] = str(exc.retry_after)
                return response, 429
            return response, 502
        return jsonify(html=render_template("recommendations.html", items=items, kind=kind))

    @app.get("/api/catalog/<kind>")
    def catalog_api(kind):
        if kind not in KINDS:
            abort(404)
        filters = parameters()
        view = presentation()
        result = store.query(kind, **filters, page=page_number() if view == "cards" else None,
                             include_genres=view == "cards")
        if view == "cards":
            filters["genre"] = result["selected_genres"]
            result["genres_html"] = render_template(
                "genre_filter.html", genres=result["available_genres"], filters=filters,
            )
            card_provider_icons(result)
            filters.update(view=view, page=result["page"])
            endpoint = "kids_listing" if filters["children"] == "only" else "listing"
            result["html"] = render_template(
                "cards.html", result=result, kind=kind, filters=filters,
                pagination=page_links(result, endpoint, dict(kind=kind, **filters)),
            )
        return jsonify(result)

    @app.errorhandler(CatalogError)
    def catalog_error(error):
        app.logger.warning("No se pudo cargar el catálogo: %s", error)
        message = translated(error_message(error))
        if request.path.startswith("/api/"):
            return jsonify(error=message), 500
        return render_template("error.html", message=message, code=500, labels=LABELS), 500

    @app.errorhandler(400)
    @app.errorhandler(404)
    @app.errorhandler(500)
    def http_error(error):
        message = _("Error interno. Consulta el registro del servidor.") if error.code == 500 else translated(error.description)
        if request.path.startswith("/api/"):
            return jsonify(error=message), error.code
        return render_template("error.html", message=message, code=error.code, labels=LABELS), error.code

    @app.after_request
    def security_headers(response):
        if "catalog_view" in request.cookies:
            response.delete_cookie("catalog_view")
        if request.endpoint in {"listing", "catalog_api"} and "children" in request.args:
            children = request.args.getlist("children")[-1]
            if children in {"all", "exclude"} and response.status_code == 200:
                response.set_cookie("children_visibility", children, max_age=31536000, httponly=True, samesite="Lax")
        if request.endpoint in {"listing", "catalog_api", "kids_listing", "detail", "person_results", "dashboard", "catalog_sync", "tmdb_batch_job"}:
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        # Same image sources on every page: SPA navigation keeps the policy of the first page loaded,
        # so a stricter page (admin, Pick film with AI) would block posters on later catalog pages.
        image_sources = " http: https:"
        swagger_sources = " https://cdn.jsdelivr.net" if request.endpoint == "api_docs" else ""
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' https://cdn.jsdelivr.net; "
            f"script-src 'self'{swagger_sources}; img-src 'self' data:{image_sources}; "
            "frame-src https://www.youtube-nocookie.com; base-uri 'none'; frame-ancestors 'none'"
        )
        return response

    return app


def main(argv=None):
    parser = argparse.ArgumentParser(description="Explorador local de catálogos Xtream Codes")
    parser.add_argument("--db", default=os.environ.get("IPTV_DB_PATH", str(DEFAULT_DB)), help="Ruta de SQLite")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("sync", help="Añadir novedades y actualizar cambios, conservando el catálogo y TMDB")
    commands.add_parser("stats", help="Mostrar totales y categorías más grandes")
    search = commands.add_parser("search", help="Buscar en canales, películas y series")
    search.add_argument("query")
    export = commands.add_parser("export", help="Exportar movies.csv o series.csv")
    export.add_argument("destination", type=Path)
    serve = commands.add_parser("serve", help="Abrir el servidor web local")
    serve.add_argument("--port", type=int, default=5000)
    serve.add_argument("--no-reload", action="store_true", help="Desactivar la recarga automática al editar Python")
    args = parser.parse_args(argv)

    try:
        store = CatalogStore(args.db)
        if args.command == "sync":
            client = XtreamClient.from_env()
            try:
                result = store.sync(client)
            finally:
                client.close()
            print("Sincronización completada:")
            for table, total in result.items():
                changes = store.sync_report[table]
                print(f"  {table}: {total} guardados; {changes['new']} nuevos, "
                      f"{changes['updated']} actualizados, {changes['unchanged']} sin cambios, "
                      f"{changes['excluded']} excluidos, {changes['removed_excluded']} retirados por exclusión, "
                      f"{changes['unavailable']} ya no ofrecidos por el proveedor, {changes['restored']} de nuevo disponibles, "
                      f"{changes['excluded_orphaned']} omitidos sin información, {changes['removed_orphaned']} huérfanos eliminados")
            for table, extra in store.duplicates.items():
                print(f"Aviso: {table} tenía {extra} IDs repetidos; se conservó el último de cada uno.")
        elif args.command == "stats":
            stats = store.stats()
            for kind, total in stats["totals"].items():
                print(f"{LABELS[kind]}: {total}")
            print(f"Última sincronización (UTC): {stats['synced_at'] or 'Nunca'}")
            print("\nCategorías más grandes:")
            if stats["largest"]:
                frame = pd.DataFrame(stats["largest"])
                frame["kind"] = frame["kind"].map(LABELS)
                print(frame.rename(columns={"kind": "Tipo", "category": "Categoría", "total": "Total"}).to_string(index=False))
            else:
                print("Sin datos. Ejecuta: python app.py sync")
        elif args.command == "search":
            if not args.query.strip():
                raise CatalogError("Introduce un texto de búsqueda no vacío.")
            for kind in KINDS:
                result = store.query(kind, q=args.query.strip())
                print(f"\n{LABELS[kind]} ({result['total']}):")
                if not result["total"]:
                    print("Sin resultados.")
                for item in result["items"]:
                    print(f"  {item['id']} | {item['name']} | {item['category_name']}")
        elif args.command == "export":
            kind = args.destination.stem.lower()
            if kind not in {"movies", "series"} or args.destination.suffix.lower() != ".csv":
                raise CatalogError("El destino debe llamarse movies.csv o series.csv (puede incluir una carpeta).")
            total = store.export(kind, args.destination)
            print(f"Exportados {total} registros a {args.destination}.")
        elif args.command == "serve":
            if not 1 <= args.port <= 65535:
                raise CatalogError("El puerto debe estar entre 1 y 65535.")
            local_app = create_app(args.db)
            local_app.config["TEMPLATES_AUTO_RELOAD"] = True
            local_app.run(
                host="127.0.0.1", port=args.port, debug=False, use_reloader=not args.no_reload
            )
    except (CatalogError, sqlite3.Error, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
