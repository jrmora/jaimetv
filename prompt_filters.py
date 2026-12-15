"""Extract verifiable constraints from a free-text recommendation prompt in Spanish.

Constraints that the catalog metadata can check (kind, genre, platform, year, runtime, reference
title, watched) become exact filters. The remaining free text is left for semantic ranking.
Anything that cannot be checked is reported in `notes` instead of being guessed; negations are
always removed from the semantic query because embeddings place "no violento" next to "violento".
"""

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date

from i18n import N_, _
from platforms import platform_name

KINDS = ("movies", "series")
KIND_LABELS = {"movies": N_("películas"), "series": N_("series")}

# concept: (prompt terms, movie genres, series genres), with TMDB genre names as stored in the catalog.
# Concept names are shown to the user (translated with _(concept)).
GENRES = {
    N_("ciencia ficción"): (("ciencia ficcion", "ciencia-ficcion", "sci-fi", "scifi"), ("Ciencia ficción",), ("Sci-Fi & Fantasy",)),
    N_("fantasía"): (("fantasia", "fantastica", "fantasticas", "fantastico", "fantasticos"), ("Fantasía",), ("Sci-Fi & Fantasy",)),
    N_("comedia"): (("comedia", "comedias", "comica", "comicas", "comico", "comicos", "humor"), ("Comedia",), ("Comedia",)),
    N_("terror"): (("terror", "horror", "miedo"), ("Terror",), ()),
    N_("suspense"): (("suspense", "suspenso", "thriller", "thrillers"), ("Suspense",), ()),
    N_("misterio"): (("misterio", "misterios"), ("Misterio",), ("Misterio",)),
    N_("acción"): (("accion",), ("Acción",), ("Action & Adventure",)),
    N_("aventura"): (("aventura", "aventuras"), ("Aventura",), ("Action & Adventure",)),
    N_("animación"): (("animacion", "animada", "animadas", "animado", "animados", "dibujos animados"), ("Animación",), ("Animación",)),
    N_("documental"): (("documental", "documentales"), ("Documental",), ("Documental",)),
    N_("drama"): (("drama", "dramas", "dramatica", "dramaticas", "dramatico", "dramaticos"), ("Drama",), ("Drama",)),
    N_("romance"): (("romance", "romantica", "romanticas", "romantico", "romanticos"), ("Romance",), ("Romance",)),
    N_("crimen"): (("crimen", "criminal", "policiaca", "policiacas", "policiaco", "policiacos", "policial", "policiales"), ("Crimen",), ("Crimen",)),
    N_("bélica"): (("belica", "belicas", "belico", "belicos", "de guerra"), ("Bélica",), ("War & Politics",)),
    N_("historia"): (("historica", "historicas", "historico", "historicos"), ("Historia",), ("Historia",)),
    N_("western"): (("western", "westerns", "del oeste", "vaqueros"), ("Western",), ("Western",)),
    N_("familia"): (("familiar", "familiares", "para toda la familia", "en familia"), ("Familia",), ("Familia",)),
    N_("música"): (("musical", "musicales"), ("Música",), ()),
    N_("reality"): (("reality show", "reality", "realities"), (), ("Reality",)),
}
PLATFORM_ALIASES = {"prime video": "Amazon Prime Video", "amazon prime": "Amazon Prime Video", "disney+": "Disney Plus",
                    "apple tv+": "Apple TV", "paramount+": "Paramount Plus"}
# TMDB has no horror or thriller genre for series: their (English) keywords stand in. "terrorism" must not match.
SERIES_KEYWORDS = {
    "terror": re.compile(r"\bhorror\b|^(?:slasher|zombies?|vampires?|haunted house|ghosts?)$"),
    "suspense": re.compile(r"\bthriller\b"),
}
# Topics that are not TMDB genres. A title matches when one of its TMDB keywords (English) or its
# accent-free Spanish title/synopsis mentions the topic. Without this, the model confuses
# "navidad" with "vacaciones" (holidays).
THEMES = {
    N_("navidad"): (("navidad", "navidena", "navidenas", "navideno", "navidenos", "nochebuena", "papa noel", "santa claus"),
                    re.compile(r"christmas|santa claus|\bxmas\b"),
                    re.compile(r"\bnavid|\bnochebuena\b|\bpapa noel\b|\bsanta claus\b|\breyes magos\b")),
    N_("halloween"): (("halloween",), re.compile(r"halloween"), re.compile(r"\bhalloween\b")),
    N_("zombis"): (("zombi", "zombis", "zombie", "zombies"), re.compile(r"\bzombies?\b"), re.compile(r"\bzombi")),
    N_("vampiros"): (("vampiro", "vampiros", "vampira", "vampiras"), re.compile(r"\bvampires?\b"), re.compile(r"\bvampir")),
    N_("superhéroes"): (("superheroe", "superheroes", "superheroina", "superheroinas"),
                        re.compile(r"superhero"), re.compile(r"\bsuperheroe|\bsuperheroina")),
    N_("dinosaurios"): (("dinosaurio", "dinosaurios"), re.compile(r"dinosaur"), re.compile(r"\bdinosaurio")),
    N_("hechos reales"): (("hechos reales", "historia real", "historias reales", "basada en una historia real",
                           "biografia", "biografias", "biografica", "biograficas", "biografico", "biograficos", "biopic"),
                          re.compile(r"based on (?:a )?true stor|based on real|\bbiography\b|\bbiopic\b|historical figure"),
                          re.compile(r"\bhechos reales\b|\bhistoria real\b|\bbiografi")),
    # Racism, segregation and civil rights; "interracial" relationships or "racial harmony" are not the topic.
    N_("racismo"): (("racismo", "racista", "racistas", "racial", "raciales", "segregacion", "segregacion racial",
                     "discriminacion racial", "derechos civiles", "ku klux klan", "jim crow", "apartheid"),
                    re.compile(r"\bracism|\bracist|racial (?:segregation|discrimination|prejudice|inequality|profiling|"
                               r"issues|tension|injustice|violence|hatred)|civil rights|jim crow|ku klux|"
                               r"black lives matter|apartheid|segregation"),
                    re.compile(r"\bracis|\bsegregaci|\bderechos civiles\b|\bdiscriminacion racial\b|\bku klux\b|"
                               r"\bjim crow\b|\bapartheid\b")),
}
# "Para niños": TMDB gives no age rating, so a title is suitable for children when it has a children's genre,
# or is a nature or animal documentary, and has no adult genre or adult TMDB keyword (English).
KIDS_GENRES = {"familia", "animación", "kids"}
ADULT_GENRES = {"terror", "crimen", "suspense", "bélica", "war & politics"}
NATURE_KEYWORDS = re.compile(r"\b(?:animals?|nature|wildlife|ocean|planet earth|dinosaurs?|space|insects?|birds?|"
                             r"jungle|forest|zoo)\b")
ADULT_KEYWORDS = re.compile(r"murder|killer|abuse|rape|sexual|\bsex\b|drug|violence|\bcult\b|prison|terroris|suicide|"
                            r"crime|genocide|\bdeath\b|cannibal|porn|nudity|gore|massacre|kidnap|torture|horror")
KIDS_TERMS = (r"\b(?:(?:para|con)\s+(?:ver\s+con\s+)?(?:los\s+|mis\s+|nuestros\s+|unos\s+)?"
              r"(?:ninos|ninas|nino|nina|peques|pequenos|chicos|hijos|criaturas)|infantil(?:es)?|para\s+todas\s+las\s+edades)\b")
DECADES = {"veinte": 1920, "treinta": 1930, "cuarenta": 1940, "cincuenta": 1950, "sesenta": 1960,
           "setenta": 1970, "ochenta": 1980, "noventa": 1990}
DURATIONS = {"una hora y media": 90, "hora y media": 90, "una hora": 60, "1 hora": 60, "dos horas": 120, "2 horas": 120}
FILLER = set("""quiero quisiera busco buscando buscar dame da recomiendame recomienda recomiendas sugiereme sugiere
muestrame ensename ver mirar verla verlo algo alguna algunas algun alguno algunos una un unas unos solo solamente
unicamente de del la las el los lo que sea sean con y o para me te nos por favor estrenada estrenadas estrenado
estrenados estreno estrenos disponible disponibles en pero mas muy tipo genero titulo titulos cosa cosas otra otras
otro otros hoy ahora esta este noche buena buenas bueno buenos""".split()) | set(
    # When to watch is not what to watch: "de domingo en la mañana" must not steer the ranking.
    """lunes martes miercoles jueves viernes sabado domingo manana tarde tardes noches mediodia finde fin semana
mientras desayuno comida cena""".split())

YEAR = r"((?:19|20)\d\d)"
RELEASED = r"(?:estrenad\w*\s+)?"
YEAR_LEAD = r"(?:\s+(?:el|ano|el ano))?\s+"
END = r"(?=\s*(?:[,.;!?]|\by\b|\bpero\b|\bque\b|\bsin\b|$))"
DURATION = r"(\d{1,3}\s*(?:minutos|mins?)\b|(?:una\s+)?hora\s+y\s+media|(?:una|1)\s+hora|(?:dos|2)\s+horas)"


@dataclass
class PromptFilters:
    kinds: tuple = KINDS
    genres: list = field(default_factory=list)
    excluded_genres: list = field(default_factory=list)
    themes: list = field(default_factory=list)
    providers: list = field(default_factory=list)
    unknown_providers: list = field(default_factory=list)
    year_min: int | None = None
    year_max: int | None = None
    runtime_min: int | None = None
    runtime_max: int | None = None
    reference: str | None = None
    unseen: bool = False
    kids: bool = False
    # The years describe when the story takes place ("ambientada en los 60"), not the release date.
    setting: bool = False
    query: str = ""
    free_text: bool = False
    notes: list = field(default_factory=list)

    def matches(self, kind, genres=(), providers=(), year=None, runtime=None, watched=False, keywords=(), text=""):
        """Whether a title satisfies every strict constraint (providers: subscription platforms;
        text: accent-free casefolded title and synopsis)."""
        if kind not in self.kinds or (self.unseen and watched):
            return False
        if any(not has_theme(theme, keywords, text) for theme in self.themes):
            return False
        names = {name.casefold() for name in genres}
        if self.kids and not suitable_for_kids(names, keywords):
            return False
        for concept in self.genres:
            if not has_genre(concept, kind, names, keywords) and checkable(concept, kind):
                return False
        if any(has_genre(concept, kind, names, keywords) for concept in self.excluded_genres):
            return False
        if self.unknown_providers and not self.providers:
            return False
        if self.providers and not {platform_name(name) for name in providers} & set(self.providers):
            return False
        if self.year_min is not None or self.year_max is not None:
            low = self.year_min if self.year_min is not None else -10_000
            high = self.year_max if self.year_max is not None else 10_000
            released = year is not None and low <= year <= high
            # A film released in the period takes place in it too; otherwise TMDB's era keywords tell.
            if not released and not (self.setting and any(start <= high and end >= low for start, end in eras(keywords))):
                return False
        if kind == "movies" and (self.runtime_min is not None or self.runtime_max is not None):
            if not runtime or (self.runtime_min is not None and runtime < self.runtime_min) or (
                    self.runtime_max is not None and runtime > self.runtime_max):
                return False
        return True

    def describe(self):
        """What was understood, in the language of the request, for the user interface."""
        parts = []
        if self.kinds != KINDS:
            parts.append(_("Tipo: {kinds}", kinds=kind_names(self.kinds)) if self.kinds else _("Tipo: ninguno"))
        if self.genres:
            parts.append(_("Género: {genres}", genres=", ".join(_(concept) for concept in self.genres)))
        if self.excluded_genres:
            parts.append(_("Sin: {genres}", genres=", ".join(_(concept) for concept in self.excluded_genres)))
        if self.themes:
            parts.append(_("Tema: {themes}", themes=", ".join(_(theme) for theme in self.themes)))
        if self.providers or self.unknown_providers:
            parts.append(_("Plataforma: {platforms}", platforms=", ".join(self.providers + self.unknown_providers)))
        if (self.year_min is not None or self.year_max is not None) and self.setting:
            if self.year_min == self.year_max:
                parts.append(_("Época: {year}", year=self.year_min))
            elif self.year_max is None:
                parts.append(_("Época: {year} o posterior", year=self.year_min))
            elif self.year_min is None:
                parts.append(_("Época: {year} o anterior", year=self.year_max))
            else:
                parts.append(_("Época: {start}–{end}", start=self.year_min, end=self.year_max))
        elif self.year_min is not None or self.year_max is not None:
            if self.year_min == self.year_max:
                parts.append(_("Año: {year}", year=self.year_min))
            elif self.year_max is None:
                parts.append(_("Año: {year} o posterior", year=self.year_min))
            elif self.year_min is None:
                parts.append(_("Año: {year} o anterior", year=self.year_max))
            else:
                parts.append(_("Año: {start}–{end}", start=self.year_min, end=self.year_max))
        if self.runtime_min is not None and self.runtime_max is not None:
            parts.append(_("Duración: desde {low} min hasta {high} min", low=self.runtime_min, high=self.runtime_max))
        elif self.runtime_min is not None:
            parts.append(_("Duración: desde {low} min", low=self.runtime_min))
        elif self.runtime_max is not None:
            parts.append(_("Duración: hasta {high} min", high=self.runtime_max))
        if self.reference:
            parts.append(_("Parecido a: {reference}", reference=self.reference))
        if self.kids:
            parts.append(_("Para niños"))
        if self.unseen:
            parts.append(_("Solo no vistas"))
        if self.free_text:
            parts.append(_("Ordenado por parecido con: «{query}»", query=self.query))
        return parts


def kind_names(kinds):
    """Translated "películas", "series" or "películas y series" for a non-empty tuple of kinds."""
    if set(kinds) >= set(KINDS):
        return _("películas y series")
    return _(KIND_LABELS[kinds[0]])


def genre_names(concept, kind):
    return GENRES[concept][1 if kind == "movies" else 2]


def has_theme(theme, keywords, text):
    __, keyword_pattern, text_pattern = THEMES[theme]
    return bool(text_pattern.search(text)) or any(
        keyword_pattern.search(word.casefold()) for word in keywords if isinstance(word, str))


ERA = re.compile(r"^(1[0-9]{2}0)s$|^(\d{1,2})(?:st|nd|rd|th) century$")


def eras(keywords):
    """Periods a title takes place in, from TMDB keywords such as "1960s" or "19th century"."""
    found = []
    for word in keywords:
        match = ERA.match(word.casefold()) if isinstance(word, str) else None
        if match and match[1]:
            found.append((int(match[1]), int(match[1]) + 9))
        elif match:
            found.append(((int(match[2]) - 1) * 100, int(match[2]) * 100 - 1))
    return found


def suitable_for_kids(names, keywords=()):
    """`names`: casefolded TMDB genres of the title; `keywords`: its TMDB keywords."""
    words = [word.casefold() for word in keywords if isinstance(word, str)]
    if names & ADULT_GENRES or any(ADULT_KEYWORDS.search(word) for word in words):
        return False
    return bool(names & KIDS_GENRES) or ("documental" in names and any(NATURE_KEYWORDS.search(word) for word in words))


def checkable(concept, kind):
    return bool(genre_names(concept, kind)) or (kind == "series" and concept in SERIES_KEYWORDS)


def has_genre(concept, kind, names, keywords=()):
    """`names`: casefolded TMDB genres of the title; `keywords`: its TMDB keywords."""
    if names & {name.casefold() for name in genre_names(concept, kind)}:
        return True
    pattern = SERIES_KEYWORDS.get(concept) if kind == "series" else None
    return bool(pattern) and any(pattern.search(keyword.casefold()) for keyword in keywords if isinstance(keyword, str))


def genre_concepts(kind, genres):
    """Prompt-level genre concepts of a title, comparable between movies and series."""
    names = {name.casefold() for name in genres}
    return {concept for concept in GENRES if names & {name.casefold() for name in genre_names(concept, kind)}}


def reference_concepts(kind, genres):
    """Genres a "similar to" result must share with the reference: drama only if it is all there is."""
    reference = genre_concepts(kind, genres)
    if len(reference) > 1:
        reference.discard("drama")
    return reference


def shares_genre(reference_kind, reference_genres, kind, genres):
    """Whether a title can be "similar to" a reference (see reference_concepts)."""
    reference = reference_concepts(reference_kind, reference_genres)
    return not reference or bool(reference & genre_concepts(kind, genres))


def fold(text):
    """Accent-free, casefolded text and, for each folded character, its index in `text`."""
    chars, positions = [], []
    for index, char in enumerate(text):
        base = "".join(c for c in unicodedata.normalize("NFD", char) if not unicodedata.combining(c)).casefold()
        chars.append(base)
        positions.extend([index] * len(base))
    return "".join(chars), positions


def _duration(value):
    value = re.sub(r"\s+", " ", value)
    if value in DURATIONS:
        return DURATIONS[value]
    return int(re.match(r"\d+", value)[0])


def parse_prompt(prompt, platforms=()):
    text = unicodedata.normalize("NFC", str(prompt)).strip()
    folded, positions = fold(text)
    work = list(folded)
    removed = []
    result = PromptFilters()

    def matches(pattern):
        return list(re.finditer(pattern, "".join(work)))

    def consume(match, keep=False):
        start, end = match.span()
        work[start:end] = " " * (end - start)
        if not keep:
            removed.append((start, end))

    def original(match, group):
        start, end = match.span(group)
        return text[positions[start]:positions[end - 1] + 1].strip(" \"'«»“”")

    for match in matches(r"\b(?:parecid[oa]s?|similar(?:es)?|del estilo de|al estilo de|en la linea de)"
                         r"(?:\s+(?:a|al))?\s+(?:(?:la|el)\s+(?:serie|pelicula|peli|film)\s+)?(.+?)"
                         r"(?=\s*(?:[,;!?]|\.(?:\s|$)|\bpero\b|\bque\b|\bsin\b|\by\s+(?:que|sin|no)\b|$))")[:1]:
        result.reference = original(match, 1)
        consume(match)

    for match in matches(r"\bque no (?:he|hemos|haya|hayamos|hayas) visto\b|\bno vistas?\b|\bsin ver\b"):
        result.unseen = True
        consume(match)

    for match in matches(KIDS_TERMS):
        result.kids = True
        consume(match)

    aliases = dict(PLATFORM_ALIASES)
    for name in platforms:
        aliases[fold(name)[0]] = platform_name(name)
        aliases[fold(platform_name(name))[0]] = platform_name(name)
    lead = r"(?:\b(?:disponibles?|que (?:este|esten)(?: disponibles?)?)\s+)?\b(?:en|por)\s+(?:la plataforma\s+)?$"
    found = []
    for alias in sorted(aliases, key=len, reverse=True):
        for match in matches(r"(?<![\w+])" + re.escape(alias) + r"(?![\w+])"):
            found.append((match.start(), aliases[alias]))
            before = re.search(lead, "".join(work)[:match.start()])
            consume(match)
            if before:
                consume(before)
    result.providers = list(dict.fromkeys(name for __, name in sorted(found)))
    for match in matches(r"\b(?:disponibles?|que (?:este|esten)(?: disponibles?)?)\s+en\s+(?:la plataforma\s+)?"
                         r"([^\W_][\w+ ]*?)" + END):
        name = original(match, 1)
        result.unknown_providers.append(name)
        result.notes.append(_("No encontré la plataforma «{name}» en el catálogo; no hay títulos que mostrar con ella.",
                              name=name))
        consume(match)

    requested = set()
    for kind, pattern in (("movies", r"\b(?:peliculas?|pelis?|films?|largometrajes?)\b"), ("series", r"\b(?:series?|miniseries?)\b")):
        for match in matches(pattern):
            requested.add(kind)
            consume(match)
    result.kinds = tuple(kind for kind in KINDS if kind in requested) or KINDS

    for match in matches(r"\b(?:de\s+|que dure(?:n)?\s+|con\s+)?(menos de|como maximo|maximo|no mas de|"
                         r"que no (?:pase|dure) (?:de|mas de))\s+" + DURATION):
        value = _duration(match[2])
        result.runtime_max = value - 1 if match[1] == "menos de" else value
        consume(match)
    for match in matches(r"\b(?:de\s+|que dure(?:n)?\s+|con\s+)?(mas de|al menos|como minimo|minimo)\s+" + DURATION):
        value = _duration(match[2])
        result.runtime_min = value + 1 if match[1] == "mas de" else value
        consume(match)
    if result.runtime_min is not None or result.runtime_max is not None:
        if "series" in requested:
            result.notes.append(_("TMDB no indica la duración de las series; la duración solo se aplica a películas."))
        elif "series" in result.kinds:
            result.kinds = ("movies",)
            result.notes.append(_("Solo las películas tienen duración en TMDB; se muestran solo películas."))

    year_patterns = (
        (r"\b" + RELEASED + r"entre(?:\s+(?:el|los anos|el ano))?\s+" + YEAR + r"\s+y(?:\s+el)?\s+" + YEAR,
         lambda m: (int(m[1]), int(m[2]))),
        (r"\b" + RELEASED + r"(?:despues|posterior(?:es)?|mas recientes?|mas nuevas?)\s+(?:del?|a|al|que)" + YEAR_LEAD + YEAR,
         lambda m: (int(m[1]) + 1, None)),
        (r"\b" + RELEASED + r"(?:desde|a partir del?)" + YEAR_LEAD + YEAR, lambda m: (int(m[1]), None)),
        (r"\b" + RELEASED + r"(?:antes|anterior(?:es)?)\s+(?:del?|a|al|que)" + YEAR_LEAD + YEAR,
         lambda m: (None, int(m[1]) - 1)),
        (r"\b" + RELEASED + r"hasta" + YEAR_LEAD + YEAR, lambda m: (None, int(m[1]))),
        (r"\b(?:de\s+)?(?:los\s+)?(?:anos|decada de(?: los)?)\s+(\d0|(?:19|20)\d0|" + "|".join(DECADES) + r")s?\b"
         r"|\bde los\s+(\d0|(?:19|20)\d0|" + "|".join(DECADES) + r")s?\b",
         lambda m: _decade(m[1] or m[2])),
        (r"\b" + RELEASED + r"(?:del?|en)(?:\s+el)?(?:\s+ano)?\s+" + YEAR + r"\b",
         lambda m: (int(m[1]), int(m[1])) if int(m[1]) <= date.today().year + 1 else None),
    )
    setting_lead = r"\b(?:ambientad[ao]s?|situad[ao]s?|que (?:transcurr|ocurr|suced)\w*)(?:\s+(?:en|a))?\s*$"
    for pattern, bounds in year_patterns:
        for match in matches(pattern):
            values = bounds(match)
            if values is None:
                continue
            low, high = values
            result.year_min = low if low is not None else result.year_min
            result.year_max = high if high is not None else result.year_max
            lead = re.search(setting_lead, "".join(work)[:match.start()])
            if lead:
                result.setting = True
                consume(lead)
            consume(match)

    terms = {fold(term)[0]: concept for concept, (words, __, ___) in GENRES.items() for term in words}
    alternatives = "|".join(re.escape(term) for term in sorted(terms, key=len, reverse=True))
    for match in matches(r"\b(?:sin|nada de|excepto|que no sea(?:n)?(?:\s+de)?|no(?:\s+(?:muy|demasiado|tan))?)\s+"
                         r"(?:de\s+)?(" + alternatives + r")\b"):
        if terms[match[1]] not in result.excluded_genres:
            result.excluded_genres.append(terms[match[1]])
        consume(match)
    # "Ni" always negates: "sin terror ni drama", "que no sean documentales ni (películas) bélicas".
    for match in matches(r"\bni\s+(?:de\s+)?(" + alternatives + r")\b"):
        if terms[match[1]] not in result.excluded_genres:
            result.excluded_genres.append(terms[match[1]])
        consume(match)
    for match in matches(r"\b((?:no|sin|nada(?:\s+de)?)\s+[^,.;!?]+?)(?=\s*(?:[,.;!?]|\by\b|\bpero\b|\bo\b|$))"):
        result.notes.append(_("No puedo comprobar «{phrase}» con los datos del catálogo; no se tuvo en cuenta.",
                              phrase=original(match, 1)))
        consume(match)
    for match in matches(r"\b(" + alternatives + r")\b"):
        if terms[match[1]] not in result.genres:
            result.genres.append(terms[match[1]])
        consume(match, keep=True)

    theme_terms = {fold(term)[0]: theme for theme, (words, __, ___) in THEMES.items() for term in words}
    theme_alternatives = "|".join(re.escape(term) for term in sorted(theme_terms, key=len, reverse=True))
    for match in matches(r"\b(" + theme_alternatives + r")\b"):
        if theme_terms[match[1]] not in result.themes:
            result.themes.append(theme_terms[match[1]])
        consume(match, keep=True)

    unfiltered_genre = False
    for concept in result.genres:
        missing = [kind for kind in result.kinds if not checkable(concept, kind)]
        for kind in missing:
            if kind in requested:
                unfiltered_genre = True
                result.notes.append(_("TMDB no clasifica {kind} como «{concept}»; se ordenan por parecido.",
                                      kind=_(KIND_LABELS[kind]), concept=_(concept)))
            else:
                result.kinds = tuple(value for value in result.kinds if value != kind)
                result.notes.append(_("TMDB no clasifica {kind} como «{concept}»; se muestran solo {kinds}.",
                                      kind=_(KIND_LABELS[kind]), concept=_(concept),
                                      kinds=kind_names(result.kinds) if result.kinds else _("otros tipos")))

    residual = list(text)
    for start, end in removed:
        residual[positions[start]:positions[end - 1] + 1] = " " * (positions[end - 1] + 1 - positions[start])
    result.query = re.sub(r"\s+", " ", "".join(residual)).strip(" ,.;:!?¡¿")
    genre_words = {word for term in [*terms, *theme_terms] for word in re.findall(r"\w+", term)}
    words = re.findall(r"\w+", fold(result.query)[0])
    result.free_text = unfiltered_genre or any(
        len(word) > 1 and word not in FILLER and word not in genre_words for word in words)
    return result


def _decade(value):
    start = DECADES.get(value) or (int(value) if len(value) == 4 else 1900 + int(value))
    return start, start + 9
