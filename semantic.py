"""Local text encoder for "Pick film with AI".

An INT8 ONNX build of paraphrase-multilingual-MiniLM-L12-v2 turns a text into a normalized
384-number vector; texts with close meanings get close vectors. The files are downloaded once
from Hugging Face at a pinned revision and checked against their SHA-256 before use. Heavy
modules are imported only when the model is first needed, so importing this module (or the
app) stays cheap and the deployment tests never load the model.
"""

import hashlib
import os
import platform
import threading
from pathlib import Path

import requests

from i18n import N_, Message

REPOSITORY = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
REVISION = "e8f8c211226b894fcb81acc59f3b34ba3efd5f42"
MODELS = {
    # The quantized graph is tuned per CPU family; vectors must come from the same file as the queries.
    "x86_64": ("onnx/model_quint8_avx2.onnx", "98a01d88b7de996cdea58c32ca71208c09968d143798814b2ea09d3439dc334f"),
    "arm64": ("onnx/model_qint8_arm64.onnx", "783fea82d71a58179b830a4dbd2d58447e640609e98eedf9ffa12622d375a672"),
}
ARCHITECTURES = {"x86_64": "x86_64", "amd64": "x86_64", "arm64": "arm64", "aarch64": "arm64"}
TOKENIZER = ("sentencepiece.bpe.model", "cfc8146abe2a0488e9e2a0c56de7952f7c11ab059eca145a0a727afce0db2865")
DIMENSIONS = 384
MAX_TOKENS = 128
DEFAULT_DIRECTORY = Path(__file__).resolve().with_name("models")


class SemanticUnavailable(RuntimeError):
    """The encoder cannot run here; the message is safe to show to the user (translate it with
    xtream.translated where it is shown)."""


class SemanticEncoder:
    def __init__(self, directory=None, machine=None):
        self.directory = Path(directory or os.environ.get("IPTV_MODEL_DIR") or DEFAULT_DIRECTORY)
        self.architecture = ARCHITECTURES.get((machine or platform.machine()).lower())
        self.lock = threading.Lock()
        self.session = None
        self.tokenizer = None

    @property
    def model_id(self):
        """Identifies the vectors this encoder produces; an index built with another model is stale."""
        return f"{REPOSITORY}@{REVISION[:12]}/{self.files()[0][0]}"

    def files(self):
        if self.architecture is None:
            raise SemanticUnavailable(N_("La IA no está disponible para este procesador."))
        return [MODELS[self.architecture], TOKENIZER]

    def installed_reason(self):
        """None when the runtime and CPU support the encoder (the files may still need downloading)."""
        try:
            self.files()
            import onnxruntime  # noqa: F401
            import sentencepiece  # noqa: F401
        except SemanticUnavailable as exc:
            return str(exc)
        except ImportError:
            return N_("La IA no está instalada en este servidor (requiere onnxruntime y sentencepiece, Python 3.14 o anterior).")
        return None

    def unavailable_reason(self):
        """None when the encoder can run, otherwise why not (missing runtime, files or CPU support)."""
        reason = self.installed_reason()
        if reason is None and not self.downloaded():
            return N_("Falta descargar el modelo de IA.")
        return reason

    def downloaded(self):
        return all((self.directory / name).is_file() for name, _ in self.files())

    def download(self, timeout=60):
        """Fetch missing files; a file is kept only if its SHA-256 matches the pinned value."""
        self.directory.mkdir(parents=True, exist_ok=True)
        for name, expected in self.files():
            target = self.directory / name
            if target.is_file():
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            partial = target.with_name(target.name + ".part")
            digest = hashlib.sha256()
            url = f"https://huggingface.co/{REPOSITORY}/resolve/{REVISION}/{name}"
            try:
                with requests.get(url, stream=True, timeout=timeout) as response:
                    response.raise_for_status()
                    with partial.open("wb") as handle:
                        for chunk in response.iter_content(chunk_size=1 << 20):
                            digest.update(chunk)
                            handle.write(chunk)
                if digest.hexdigest() != expected:
                    raise SemanticUnavailable(Message(N_("El archivo descargado {name} no es el esperado; se descartó."), name=name))
                os.replace(partial, target)
            except requests.RequestException:
                raise SemanticUnavailable(N_("No se pudo descargar el modelo de IA. Inténtalo más tarde.")) from None
            finally:
                partial.unlink(missing_ok=True)

    def load(self):
        with self.lock:
            if self.session is not None:
                return
            reason = self.unavailable_reason()
            if reason:
                raise SemanticUnavailable(reason)
            import onnxruntime
            import sentencepiece

            options = onnxruntime.SessionOptions()
            # One core: the VM has two and the web requests need the other one.
            options.intra_op_num_threads = 1
            options.inter_op_num_threads = 1
            options.enable_cpu_mem_arena = False
            options.enable_mem_pattern = False
            model, _ = self.files()[0]
            self.tokenizer = sentencepiece.SentencePieceProcessor(model_file=str(self.directory / TOKENIZER[0]))
            self.session = onnxruntime.InferenceSession(
                str(self.directory / model), sess_options=options, providers=["CPUExecutionProvider"],
            )

    def token_ids(self, text):
        # XLM-R ids: <s>=0, <pad>=1, </s>=2, <unk>=3; other sentencepiece ids are shifted by one.
        pieces = [3 if value == 0 else value + 1 for value in self.tokenizer.encode(str(text))]
        return [0, *pieces[:MAX_TOKENS - 2], 2]

    def encode(self, text):
        """Normalized vector of one text. Texts are never batched: the INT8 model quantizes
        activations per batch, so a vector would depend on the other texts of its batch."""
        import numpy as np

        self.load()
        ids = np.array([self.token_ids(text)], dtype=np.int64)
        feeds = {"input_ids": ids, "attention_mask": np.ones_like(ids), "token_type_ids": np.zeros_like(ids)}
        names = {item.name for item in self.session.get_inputs()}
        tokens = self.session.run(None, {name: value for name, value in feeds.items() if name in names})[0][0]
        vector = tokens.mean(axis=0)
        return (vector / max(float(np.linalg.norm(vector)), 1e-12)).astype(np.float32)
