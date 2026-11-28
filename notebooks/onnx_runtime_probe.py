"""Mesure d’un runtime de recommandation minimal, hors du notebook.

Deux processus séparés, pour que la mémoire de l’un ne fausse pas l’autre :

  export   (kernel « Python 3.14 (JaimeTV ONNX) ») : construit le texte du catalogue comme le
           notebook, calcule les embeddings ONNX INT8 et les enregistre dans ~/.cache/jaimetv-lab.
  measure  (environnement minimal : onnxruntime, tokenizers, numpy) : charge le modèle, le
           tokenizer et les embeddings précalculés, répond aux dix prompts et mesure la RAM.
"""

import argparse
import importlib
import json
import os
import platform
import resource
import sys
import time
from pathlib import Path

import numpy as np

ARTIFACTS = Path(os.environ.get("JAIMETV_LAB_DIR", Path.home() / ".cache/jaimetv-lab"))
MODEL_ID = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
MAX_LENGTH = 128
TEST_PROMPTS = [
    "Quiero solo series de ciencia ficción.",
    "Recomiéndame películas de comedia disponibles en Netflix.",
    "Busco algo de ciencia ficción disponible en Netflix.",
    "Recomiéndame algo parecido a Scary Movie.",
    "Quiero algo parecido a Scary Movie, pero no muy violento.",
    "Quiero una película de misterio con un ambiente oscuro.",
    "Dame una comedia de menos de 90 minutos.",
    "Solo series estrenadas después de 2020.",
    "Busco series de ciencia ficción disponibles en CineNube.",
    "Recomiéndame algo parecido a La nebulosa de los lunes 9843.",
]


def peak_rss_mib():
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / (1024 ** 2 if sys.platform == "darwin" else 1024)


def current_rss_mib():
    """RAM utilisée maintenant (le pic peut inclure de la mémoire temporaire déjà libérée)."""
    statm = Path("/proc/self/statm")
    if statm.exists():
        return int(statm.read_text().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 1024 ** 2
    import subprocess

    return int(subprocess.run(["ps", "-o", "rss=", "-p", str(os.getpid())],
                              capture_output=True, text=True, check=True).stdout) / 1024


def snapshot(name):
    return name, current_rss_mib(), peak_rss_mib()


def available_system_mib():
    """MemAvailable de Linux : ce qui reste pour la VM entière (application comprise); None ailleurs."""
    try:
        meminfo = Path("/proc/meminfo").read_text()
    except OSError:
        return None
    return next(int(line.split()[1]) / 1024 for line in meminfo.splitlines() if line.startswith("MemAvailable:"))


def onnx_file():
    machine = platform.machine().lower()
    if machine in {"arm64", "aarch64"}:
        return "onnx/model_qint8_arm64.onnx"
    if machine in {"x86_64", "amd64"}:
        return "onnx/model_quint8_avx2.onnx"
    raise SystemExit(f"Architecture non prise en charge : {machine}")


PAD_ID = 1


def load_tokenizer(path):
    """Tokenizer `tokenizers` (Hugging Face) : renvoie une fonction texte → ids, sans padding."""
    from tokenizers import Tokenizer

    tokenizer = Tokenizer.from_file(str(path))
    tokenizer.no_padding()  # tokenizer.json active son propre padding; encode() s’en charge.
    tokenizer.enable_truncation(max_length=MAX_LENGTH)
    return lambda texts: [item.ids for item in tokenizer.encode_batch(texts)]


def load_sentencepiece(path):
    """Tokenizer sentencepiece d’origine, environ 300 Mio de moins que `tokenizers`."""
    import sentencepiece

    processor = sentencepiece.SentencePieceProcessor(model_file=str(path))

    def ids(texts):
        # XLM-R : <s>=0, <pad>=1, </s>=2, <unk>=3; les autres ids sentencepiece sont décalés de +1.
        return [
            [0, *[3 if value == 0 else value + 1 for value in pieces][:MAX_LENGTH - 2], 2]
            for pieces in processor.encode(texts)
        ]
    return ids


def load_session(path, threads):
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    options.enable_cpu_mem_arena = False
    options.enable_mem_pattern = False
    return ort.InferenceSession(str(path), sess_options=options, providers=["CPUExecutionProvider"])


def encode(session, tokenize, texts, batch_size=1):
    """Tokens → modèle ONNX → moyenne des tokens réels (mean pooling) → vecteur normalisé.

    Un texte à la fois par défaut : le modèle INT8 quantifie dynamiquement les activations du lot
    entier, donc le vecteur d’un titre changerait selon ses voisins dans le lot.
    """
    names = {item.name for item in session.get_inputs()}
    vectors = []
    for start in range(0, len(texts), batch_size):
        batch = tokenize([str(text) for text in texts[start:start + batch_size]])
        width = max(len(ids) for ids in batch)
        input_ids = np.full((len(batch), width), PAD_ID, dtype=np.int64)
        attention_mask = np.zeros((len(batch), width), dtype=np.int64)
        for row, ids in enumerate(batch):
            input_ids[row, :len(ids)] = ids
            attention_mask[row, :len(ids)] = 1
        feeds = {"input_ids": input_ids, "attention_mask": attention_mask, "token_type_ids": np.zeros_like(input_ids)}
        tokens = session.run(None, {name: value for name, value in feeds.items() if name in names})[0]
        mask = attention_mask.astype(np.float32)[..., None]
        pooled = (tokens * mask).sum(axis=1) / np.clip(mask.sum(axis=1), 1e-9, None)
        pooled /= np.clip(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-12, None)
        vectors.append(pooled.astype(np.float32))
    return np.vstack(vectors) if vectors else np.empty((0, 384), dtype=np.float32)


def catalog_rows(database):
    """Même corpus que la cellule 2 du notebook : titres TMDB associés, cache à jour, regroupés par TMDB."""
    import sqlite3

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from catalog import fingerprint

    grouped = {}
    connection = sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)
    try:
        for kind, table, key in (("movies", "movies", "stream_id"), ("series", "series", "series_id")):
            rows = connection.execute(
                f"""SELECT CAST(s.{key} AS TEXT), s.raw_json, m.fingerprint, m.payload
                    FROM {table} AS s
                    JOIN tmdb_metadata AS m
                      ON m.kind = ? AND m.record_id = CAST(s.{key} AS TEXT) AND m.country = 'CA'
                    WHERE json_extract(m.payload, '$.status') = 'matched'""",
                (kind,),
            )
            for record_id, raw_json, cached_fingerprint, payload_json in rows:
                if fingerprint(json.loads(raw_json)) != cached_fingerprint:
                    continue
                payload = json.loads(payload_json)
                title = payload.get("title") if isinstance(payload.get("title"), str) else ""
                if payload.get("id") is None or not title.strip():
                    continue
                overview = payload.get("overview") if isinstance(payload.get("overview"), str) else ""
                genres = payload.get("genres") if isinstance(payload.get("genres"), list) else []
                genres = [name.strip() for name in genres if isinstance(name, str) and name.strip()]
                text = " ".join(part for part in (title, " ".join(genres), overview) if part).strip()
                entry = grouped.setdefault((kind, int(payload["id"])), {
                    "kind": kind, "tmdb_id": int(payload["id"]), "title": title, "record_ids": [], "text": "",
                })
                entry["record_ids"].append(record_id)
                entry["text"] = entry["text"] or text
    finally:
        connection.close()
    return [grouped[key] for key in sorted(grouped)]


def export(arguments):
    from huggingface_hub import hf_hub_download

    model_path = Path(hf_hub_download(MODEL_ID, onnx_file()))
    print(f"Modèle : {model_path.name} ({model_path.stat().st_size / 1024 ** 2:.1f} Mio)")
    sentencepiece_path = Path(hf_hub_download(MODEL_ID, "sentencepiece.bpe.model"))
    rows = catalog_rows(arguments.database)
    texts = [row["text"] or row["title"] for row in rows]
    print(f"Titres du catalogue : {len(rows)}")

    # Les tokenizers légers doivent produire les mêmes tokens que celui de transformers (sur le Mac;
    # le serveur n’installe pas transformers, trop lourd).
    try:
        from transformers import AutoTokenizer
    except ImportError:
        print("transformers absent : comparaison des tokens ignorée.")
    else:
        tokenizer_path = Path(hf_hub_download(MODEL_ID, "tokenizer.json"))
        expected = AutoTokenizer.from_pretrained(MODEL_ID)(texts, truncation=True, max_length=MAX_LENGTH)["input_ids"]
        for name, tokenize in (("tokenizers", load_tokenizer(tokenizer_path)),
                               ("sentencepiece", load_sentencepiece(sentencepiece_path))):
            different = sum(ids != reference for ids, reference in zip(tokenize(texts), expected))
            print(f"Tokens {name} différents de transformers : {different} sur {len(texts)}")

    tokenize = load_sentencepiece(sentencepiece_path)  # le même tokenizer que le runtime minimal
    session = load_session(model_path, threads=arguments.threads)
    started = time.perf_counter()
    parts = []
    for start in range(0, len(texts), 500):
        parts.append(encode(session, tokenize, texts[start:start + 500]))
        done, elapsed = start + len(parts[-1]), time.perf_counter() - started
        print(f"  {done}/{len(texts)} titres · {elapsed:.0f} s · reste environ {elapsed / done * (len(texts) - done):.0f} s", flush=True)
    embeddings = np.vstack(parts)
    print(f"Embeddings : {embeddings.shape}, {time.perf_counter() - started:.1f} s avec {arguments.threads} thread(s)")
    print(f"RAM maximale de l’indexation : {peak_rss_mib():.0f} Mio")

    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    np.save(ARTIFACTS / "catalog_embeddings.npy", embeddings)
    np.save(ARTIFACTS / "prompt_embeddings.npy", encode(session, tokenize, TEST_PROMPTS))
    (ARTIFACTS / "catalog_index.json").write_text(json.dumps(
        [{key: row[key] for key in ("kind", "tmdb_id", "title", "record_ids")} for row in rows],
        ensure_ascii=False,
    ))
    (ARTIFACTS / "manifest.json").write_text(json.dumps({
        "model": str(model_path), "sentencepiece": str(sentencepiece_path), "titles": len(rows),
    }))
    size = (ARTIFACTS / "catalog_embeddings.npy").stat().st_size / 1024 ** 2
    print(f"Artefacts enregistrés dans {ARTIFACTS} (embeddings : {size:.1f} Mio)")


def measure(arguments):
    system_before = available_system_mib()
    phases = [snapshot("Python + numpy")]
    manifest = json.loads((ARTIFACTS / "manifest.json").read_text())

    import onnxruntime  # noqa: F401  (mesure le coût de l’import seul)
    importlib.import_module(arguments.tokenizer)
    phases.append(snapshot(f"Import onnxruntime + {arguments.tokenizer}"))

    if arguments.tokenizer == "sentencepiece":
        tokenize = load_sentencepiece(manifest["sentencepiece"])
    else:
        tokenize = load_tokenizer(Path(manifest["sentencepiece"]).with_name("tokenizer.json"))
    phases.append(snapshot("Tokenizer chargé"))

    started = time.perf_counter()
    session = load_session(manifest["model"], threads=1)
    load_seconds = time.perf_counter() - started
    phases.append(snapshot("Modèle ONNX chargé (1 thread)"))

    embeddings = np.load(ARTIFACTS / "catalog_embeddings.npy")
    if arguments.float16:
        embeddings = embeddings.astype(np.float16)
    index = json.loads((ARTIFACTS / "catalog_index.json").read_text())
    phases.append(snapshot(f"Embeddings du catalogue ({embeddings.dtype})"))

    def top5(query):
        return np.argsort(-(embeddings @ query.astype(embeddings.dtype)), kind="stable")[:5]

    latencies = []
    results = []
    for prompt in TEST_PROMPTS:
        started = time.perf_counter()
        top = top5(encode(session, tokenize, [prompt])[0])
        latencies.append((time.perf_counter() - started) * 1000)
        results.append(top)
    phases.append(snapshot("Après les dix prompts"))
    system_after = available_system_mib()

    # Référence : vecteurs des prompts calculés pendant l’export, sur cette même machine.
    reference = np.load(ARTIFACTS / "prompt_embeddings.npy")
    same_top5 = sum(set(top) == set(top5(vector)) for top, vector in zip(results, reference))

    print(f"Python {platform.python_version()} · {platform.machine()} · {len(index)} titres · tokenizer {arguments.tokenizer}")
    print(f"{'Phase':<40}{'RAM actuelle':>14}{'Δ actuelle':>12}{'RAM max':>10}")
    previous = 0.0
    for name, current, peak in phases:
        print(f"{name:<40}{current:>14.1f}{current - previous:>12.1f}{peak:>10.1f}")
        previous = current
    print(f"Chargement du modèle : {load_seconds:.2f} s")
    print(f"Latence par prompt : moyenne {np.mean(latencies):.1f} ms, max {np.max(latencies):.1f} ms")
    print(f"Top-5 identiques à la référence : {same_top5} sur {len(TEST_PROMPTS)}")
    if system_before is not None:
        print(f"Mémoire disponible du système : {system_before:.0f} Mio avant, {system_after:.0f} Mio après "
              f"(le reste de la VM, application comprise)")
    for prompt, top in zip(TEST_PROMPTS[:3], results):
        print(f"  {prompt} → {', '.join(index[position]['title'] for position in top)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    export_parser = commands.add_parser("export")
    export_parser.add_argument("--database", type=Path, default=Path(__file__).resolve().parents[1] / "catalog.db")
    export_parser.add_argument("--threads", type=int, default=os.cpu_count() or 1)
    measure_parser = commands.add_parser("measure")
    measure_parser.add_argument("--float16", action="store_true", help="garder les embeddings en float16")
    measure_parser.add_argument("--tokenizer", choices=["sentencepiece", "tokenizers"], default="sentencepiece")
    arguments = parser.parse_args()
    export(arguments) if arguments.command == "export" else measure(arguments)


if __name__ == "__main__":
    main()
