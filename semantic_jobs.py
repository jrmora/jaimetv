import threading

import numpy as np

from i18n import N_, error_message
from semantic import SemanticUnavailable


class SemanticIndexer:
    """One cancellable background job that keeps a vector per TMDB title for Pick film with AI.

    The first run is started from Administración (download + whole catalog). Afterwards every catalog
    sync and TMDB batch calls start(automatic=True), which only encodes new or changed titles.
    """

    def __init__(self, store, logger, encoder, on_finish=None):
        self.store = store
        self.logger = logger
        self.encoder = encoder
        self.on_finish = on_finish
        self.lock = threading.Lock()
        self.cancelled = threading.Event()
        self.state = {"status": "idle"}

    def status(self):
        with self.lock:
            return dict(self.state)

    def cancel(self):
        with self.lock:
            if self.state["status"] == "running":
                self.cancelled.set()
            return dict(self.state)

    def start(self, automatic=False):
        """False when already running, or when an automatic run has nothing to keep up to date."""
        if automatic and (self.encoder.installed_reason() or not self.store.semantic_vector_count()):
            return False
        with self.lock:
            if self.state["status"] == "running":
                return False
            self.cancelled.clear()
            self.state = {"status": "running", "phase": "prepare", "total": 0, "processed": 0, "automatic": automatic}
            try:
                threading.Thread(target=self.run, name="semantic-index", daemon=True).start()
            except RuntimeError:
                self.state.update(status="failed", error=N_("No se pudo iniciar la indexación."))
                self.logger.error("No se pudo iniciar el hilo de indexación IA.")
                return False
        return True

    def update(self, **values):
        with self.lock:
            self.state.update(values)

    def run(self):
        try:
            self._run()
        finally:
            if self.on_finish:
                self.on_finish()

    def _run(self):
        try:
            reason = self.encoder.installed_reason()
            if reason:
                raise SemanticUnavailable(reason)
            if not self.encoder.downloaded():
                self.update(phase="download")
                self.encoder.download()
            model = self.encoder.model_id
            pending, catalog = self.store.semantic_pending(model)
            self.update(phase="indexing", total=len(pending), catalog=catalog)
            for kind, tmdb_id, text, digest in pending:
                if self.cancelled.is_set():
                    break
                vector = np.asarray(self.encoder.encode(text), dtype=np.float32)
                self.store.save_semantic_vector(kind, tmdb_id, model, digest, vector.tobytes())
                with self.lock:
                    self.state["processed"] += 1
            self.update(status="cancelled" if self.cancelled.is_set() else "completed")
        except SemanticUnavailable as exc:
            self.logger.warning("Indexación IA detenida: %s", exc)
            self.update(status="failed", error=error_message(exc))
        except Exception:
            self.logger.exception("Error inesperado durante la indexación IA.")
            self.update(status="failed", error=N_("No se pudo completar la indexación. Los títulos ya indexados se conservan."))
