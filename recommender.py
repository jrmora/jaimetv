"""Pick film with AI: turns a prompt into a ranked list of catalog titles.

Strict constraints come from prompt_filters; the subjective rest is ranked by meaning with the vectors
of semantic_jobs. Rules validated in notebooks/onnx_runtime_probe.py (`prompts` command):
titles without a synopsis are not ranked by similarity (their vector only holds title and genres),
"similar to X" keeps X's genres and leaves out X's own saga, and non-Latin titles stay in their own
catalog. Personal filters (blocked titles, children's preference) are deliberately not applied.
"""

import re
import threading
import time

import numpy as np

from catalog import record_timing
from i18n import N_, _, translated
from prompt_filters import KINDS, fold, genre_concepts, parse_prompt, reference_concepts
from semantic import DIMENSIONS, SemanticUnavailable
from tmdb import TMDBError

PAGE_SIZE = 20
# Beyond the closest titles, similarity no longer means much; strict-filter lists are not capped.
SIMILAR_LIMIT = 100
# "Similar to X": synopsis similarity alone favours plots that merely share words (Shrek → monster
# stories). Weights chosen in the lab on six references (Shrek, Toy Story, Scary Movie, Stranger
# Things, Forrest Gump, Game of Thrones); shared TMDB keywords are the strongest signal.
GENRE_WEIGHT = 0.3
POPULARITY_WEIGHT = 0.1
KEYWORD_WEIGHT = 2.0
REQUEST_WORDS = set("""quiero quisiera busco buscando dame recomiendame recomienda recomiendas sugiereme sugiere
muestrame ensename algo alguna algun alguno ver mirar""".split())
# Shown on the empty Pick film with AI page, one group per capability. Each was checked on the real
# catalog; "search" examples must go to the classic search, the others to the AI (see test_pick).
# Titles and descriptions are translated where they are shown; the prompts stay in Spanish, the only
# language the prompt parser understands.
PROMPT_EXAMPLES = [
    (N_("Género y tipo"), N_("Filtra por películas o series y por géneros, también excluyéndolos."), "ai",
     ["Series de ciencia ficción", "Comedia romántica sin drama", "Un thriller de crimen"]),
    (N_("Plataforma"), N_("Solo lo que está en tus plataformas de suscripción."), "ai",
     ["Series de ciencia ficción en Netflix", "Películas de acción en Prime Video", "Comedias en Disney+"]),
    (N_("Época y duración"), N_("Años, décadas y duración máxima o mínima."), "ai",
     ["Comedias de los 90 de menos de hora y media", "Series estrenadas después de 2020",
      "Un western clásico de antes de 1970"]),
    (N_("Temas"), N_("Navidad, Halloween, vampiros, zombis, superhéroes, dinosaurios…"), "ai",
     ["Comedias de navidad", "Series de vampiros", "Películas de superhéroes", "Algo con dinosaurios"]),
    (N_("Describe lo que te apetece"), N_("La IA compara tu descripción con la sinopsis de cada título."), "ai",
     ["Una película de misterio con un ambiente oscuro", "Un documental sobre el espacio",
      "Una historia de amor que haga llorar", "Una película sobre un robo perfecto"]),
    (N_("Parecido a un título"), N_("También con títulos de Latinoamérica; la saga se excluye."), "ai",
     ["Algo parecido a Shrek", "Parecido a Juego de tronos", "Parecido a Stranger Things",
      "Parecido a volver al futuro"]),
    (N_("Lo que no has visto"), N_("Usa tus marcas de «visto»."), "ai",
     ["Películas de superhéroes que no he visto", "Comedias de navidad que no he visto"]),
    (N_("Búsqueda clásica"), N_("Un nombre corto busca por título, actor o director."), "search",
     ["Tom Hanks", "Christopher Nolan", "Matrix"]),
]


def looks_like_title(prompt, filters):
    """A short name with nothing the AI understands (Matrix, Tom Hanks) goes to the classic search."""
    if (filters.kinds != KINDS or filters.genres or filters.excluded_genres or filters.providers
            or filters.unknown_providers or filters.reference or filters.unseen or filters.kids or filters.notes
            or any(value is not None for value in (filters.year_min, filters.year_max,
                                                    filters.runtime_min, filters.runtime_max))):
        return False
    words = re.findall(r"\w+", fold(prompt)[0])
    return 0 < len(words) <= 5 and not REQUEST_WORDS & set(words)


class Catalog:
    """In-memory copy of what ranking needs: one row per TMDB title, vectors aligned with `titles`."""

    def __init__(self, titles, vectors):
        self.titles = list(titles.values())
        self.positions = {(entry["kind"], entry["tmdb_id"]): index for index, entry in enumerate(self.titles)}
        self.matrix = np.zeros((len(self.titles), DIMENSIONS), dtype=np.float32)
        self.indexed = np.zeros(len(self.titles), dtype=bool)
        for key_value, blob in vectors.items():
            index = self.positions.get(key_value)
            if index is not None and len(blob) == DIMENSIONS * 4:
                self.matrix[index] = np.frombuffer(blob, dtype=np.float32)
                self.indexed[index] = True
        self.latin = np.array([entry["latin"] for entry in self.titles], dtype=bool)
        self.described = np.array([entry["overview"] for entry in self.titles], dtype=bool)
        self.votes = np.array([entry["votes"] for entry in self.titles], dtype=float)
        self.names = [[fold(name)[0] for name in entry["titles"]] for entry in self.titles]
        self.concepts = [genre_concepts(entry["kind"], entry["genres"]) for entry in self.titles]
        self.keywords = [{word.casefold() for word in entry["keywords"]} for entry in self.titles]
        self.texts = [fold(entry["text"])[0] for entry in self.titles]
        # 0 for no votes, about 1 for 10 000 votes.
        self.popularity = np.log10(self.votes + 1) / 4
        self.platforms = sorted({name for entry in self.titles for name in entry["providers"]})
        self.records = {(entry["kind"], record_id): index
                        for index, entry in enumerate(self.titles) for record_id in entry["record_ids"]}


def saga_names(names):
    """A title's names plus their base name, without a subtitle or a trailing number:
    "Fast & Furious X" and "Regreso al futuro II" also exclude the rest of their saga."""
    result = list(names)
    for name in names:
        base = re.split(r"\s*(?::| - )\s*", name, maxsplit=1)[0]
        base = re.sub(r"(?:\s+(?:\d+|[ivxlc]+))+$", "", base).strip()
        if base != name and len(base) >= 4 and base not in result:
            result.append(base)
    return result


class TitleLookup:
    """Finds a title the catalog names differently (Latin American "Volver al futuro" is "Regreso al
    futuro" in TMDB es-ES) through TMDB search, which knows every country's titles.

    Answers are kept in memory: [] means TMDB knows nothing, a list holds (kind, tmdb_id, title) in
    TMDB's order. A request waits at most `timeout` seconds; a slower answer is kept for the next try.
    Errors are not kept, so a pause or network failure is retried later.
    """

    def __init__(self, client_factory, logger=None, timeout=3.0, limit=500):
        self.client_factory = client_factory
        self.logger = logger
        self.timeout = timeout
        self.limit = limit
        self.lock = threading.Lock()
        self.cache = {}
        self.pending = {}

    def __call__(self, query):
        key = fold(" ".join(str(query).split()))[0]
        with self.lock:
            if key in self.cache:
                return self.cache[key]
            thread = self.pending.get(key)
            if thread is None:
                thread = self.pending[key] = threading.Thread(
                    target=self._fetch, args=(key, query), name="tmdb-title-lookup", daemon=True)
                thread.start()
        started = time.perf_counter()
        thread.join(self.timeout)
        record_timing("title_lookup", started)
        with self.lock:
            return self.cache.get(key)

    def _fetch(self, key, query):
        try:
            found = self.client_factory().find_titles(query)
        except Exception as exc:
            # TMDBError messages are safe to log; other errors could carry credential-bearing URLs.
            if self.logger:
                self.logger.warning("No se pudo buscar un título en TMDB: %s",
                                    exc if isinstance(exc, TMDBError) else type(exc).__name__)
            found = None
        with self.lock:
            self.pending.pop(key, None)
            if found is not None:
                if len(self.cache) >= self.limit:
                    self.cache.pop(next(iter(self.cache)))
                self.cache[key] = found


class Recommender:
    def __init__(self, store, encoder, max_age=900, title_lookup=None):
        self.store = store
        self.encoder = encoder
        self.title_lookup = title_lookup
        self.max_age = max_age
        self.lock = threading.Lock()
        self.load_lock = threading.Lock()
        self.catalog = None
        self.loaded_at = 0.0
        self.generation = 0
        self.loaded_generation = 0
        self.refreshing = False

    def invalidate(self):
        with self.lock:
            self.generation += 1

    def snapshot(self):
        """Current in-memory catalog. Loading takes seconds on the VM, so once there is one, a stale copy
        keeps answering while a background thread reloads it; only the very first request waits."""
        with self.lock:
            catalog = self.catalog
            stale = self.loaded_generation != self.generation or time.monotonic() - self.loaded_at > self.max_age
            if catalog is not None and stale and not self.refreshing:
                self.refreshing = True
                threading.Thread(target=self._refresh, name="recommender-refresh", daemon=True).start()
        return catalog if catalog is not None else self._refresh()

    def _refresh(self):
        with self.load_lock:
            try:
                with self.lock:
                    if self.catalog is not None and not self.refreshing:
                        return self.catalog
                    generation = self.generation
                try:
                    model = self.encoder.model_id
                except SemanticUnavailable:
                    model = None
                vectors = self.store.semantic_vectors(model) if model else {}
                catalog = Catalog(self.store.semantic_titles(), vectors)
                with self.lock:
                    self.catalog, self.loaded_at, self.loaded_generation = catalog, time.monotonic(), generation
                return catalog
            finally:
                with self.lock:
                    self.refreshing = False

    def parse(self, prompt):
        return parse_prompt(prompt, self.snapshot().platforms)

    @staticmethod
    def similar_scores(catalog, position, genres):
        """Synopsis similarity plus shared genres, popularity and shared TMDB keywords."""
        def overlap(reference, other):
            return len(reference & other) / len(reference | other) if reference and other else 0.0

        keywords = catalog.keywords[position]
        shared_genres = np.array([overlap(genres, concepts) for concepts in catalog.concepts], dtype=np.float32)
        shared_keywords = np.array([overlap(keywords, words) for words in catalog.keywords], dtype=np.float32)
        return (catalog.matrix @ catalog.matrix[position] + GENRE_WEIGHT * shared_genres
                + POPULARITY_WEIGHT * catalog.popularity + KEYWORD_WEIGHT * shared_keywords)

    def recommend(self, prompt, page=1):
        catalog = self.snapshot()
        filters = parse_prompt(prompt, catalog.platforms)
        notes = list(filters.notes)
        watched = set()
        if filters.unseen:
            for kind in KINDS:
                watched.update(catalog.records.get((kind, record_id)) for record_id in self.store.watched_record_ids(kind))
        mask = catalog.latin & np.array([
            filters.matches(entry["kind"], entry["genres"], entry["providers"], entry["year"], entry["runtime"],
                            watched=index in watched, keywords=entry["keywords"], text=catalog.texts[index])
            for index, entry in enumerate(catalog.titles)], dtype=bool)

        order, reference, scores = "votes", None, catalog.votes
        wants_similarity = bool(filters.reference or filters.free_text)
        reason = self.encoder.unavailable_reason() if wants_similarity else None
        if wants_similarity and not reason and not catalog.indexed.any():
            reason = N_("El índice de IA todavía no existe.")
        understood = filters.describe()
        if filters.reference:
            wanted = fold(filters.reference)[0]
            found = [index for index, names in enumerate(catalog.names) if wanted in names]
            position = max(found, key=lambda index: catalog.votes[index]) if found else None
            missing = _("No encontré «{title}» en el catálogo.", title=filters.reference)
            # Saga: titles containing the reference's name; via TMDB, also the typed name and TMDB's other answers.
            typed_names, saga_positions = [], set()
            if position is None and self.title_lookup:
                tmdb = self.title_lookup(filters.reference)
                position = next((catalog.positions[(kind, tmdb_id)] for kind, tmdb_id, __ in tmdb or []
                                 if (kind, tmdb_id) in catalog.positions), None)
                if position is not None:
                    typed_names.append(wanted)
                    saga_positions = {catalog.positions[(kind, tmdb_id)] for kind, tmdb_id, __ in tmdb
                                      if (kind, tmdb_id) in catalog.positions}
                    typed = _("Parecido a: {reference}", reference=filters.reference)
                    found_as = _("Parecido a: {title} (buscaste «{reference}»)",
                                 title=catalog.titles[position]["titles"][0], reference=filters.reference)
                    understood = [found_as if part == typed else part for part in understood]
                elif tmdb:
                    missing = _("«{title}» ({tmdb_title}) está en TMDB, pero no en tu catálogo.",
                                title=filters.reference, tmdb_title=tmdb[0][2])
                elif tmdb is None:
                    missing = _("No encontré «{title}» en el catálogo y no se pudo consultar TMDB a tiempo.",
                                title=filters.reference)
            if position is None:
                notes.append(missing)
                mask[:] = False
            else:
                reference = catalog.titles[position]
                saga = re.compile("|".join(r"(?<!\w)" + re.escape(name) + r"(?!\w)"
                                           for name in saga_names([*catalog.names[position], *typed_names])))
                genres = reference_concepts(reference["kind"], reference["genres"])
                mask &= np.array([
                    (not genres or bool(genres & concepts)) and not any(saga.search(name) for name in names)
                    and index not in saga_positions
                    for index, (names, concepts) in enumerate(zip(catalog.names, catalog.concepts))], dtype=bool)
                if not reason and catalog.indexed[position]:
                    order, scores = "similar", self.similar_scores(catalog, position, genres)
                elif not reason:
                    reason = N_("Ese título todavía no está indexado.")
        elif filters.free_text and not reason:
            # Popularity keeps obscure titles with a few votes from outranking well-known ones.
            order, scores = "similar", (catalog.matrix @ self.encoder.encode(filters.query)
                                        + POPULARITY_WEIGHT * catalog.popularity)
        if reason and wants_similarity:
            notes.append(_("{reason} Se muestran los más votados que cumplen lo demás.", reason=translated(reason)))
        if order == "similar":
            mask &= catalog.described & catalog.indexed
            missing = int((~catalog.indexed).sum())
            if missing:
                notes.append(_("Hay {count} títulos sin indexar todavía; no se comparan por parecido.", count=missing))

        candidates = np.flatnonzero(mask)
        ranked = candidates[np.argsort(-scores[candidates], kind="stable")]
        if order == "similar":
            ranked = ranked[:SIMILAR_LIMIT]
        pages = max(1, -(-len(ranked) // PAGE_SIZE))
        page = min(max(1, page), pages)
        items = []
        for index in ranked[(page - 1) * PAGE_SIZE:page * PAGE_SIZE]:
            entry = catalog.titles[index]
            items.append({"kind": entry["kind"], "tmdb_id": entry["tmdb_id"], "record_id": entry["record_ids"][0],
                          "title": entry["titles"][0] if entry["titles"] else "", "score": float(scores[index])})
        return {
            "filters": filters, "understood": understood, "notes": notes, "order": order,
            "reference": reference and {"kind": reference["kind"], "record_id": reference["record_ids"][0],
                                        "title": reference["titles"][0]},
            "items": items, "total": len(ranked), "page": page, "pages": pages,
        }
