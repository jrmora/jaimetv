import hashlib
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import requests

import semantic
from semantic import SemanticEncoder, SemanticUnavailable

ROOT = Path(__file__).resolve().parents[1]
FAKE_RUNTIME = {"onnxruntime": types.ModuleType("onnxruntime"), "sentencepiece": types.ModuleType("sentencepiece")}


class FakeResponse:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *error):
        return False

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size):
        yield self.body


class SemanticEncoderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)

    def encoder(self, machine="x86_64"):
        return SemanticEncoder(self.directory, machine=machine)

    def test_download_keeps_only_files_with_the_pinned_hash(self):
        body = b"model bytes"
        digest = hashlib.sha256(body).hexdigest()
        with patch.object(semantic.requests, "get", return_value=FakeResponse(body)) as get:
            with self.assertRaisesRegex(SemanticUnavailable, "no es el esperado"):
                self.encoder().download()
            self.assertEqual(list(self.directory.rglob("*.*")), [])
            with patch.dict(semantic.MODELS, {"x86_64": ("onnx/model.onnx", digest)}), \
                    patch.object(semantic, "TOKENIZER", ("tokenizer.model", digest)):
                encoder = self.encoder()
                encoder.download()
                self.assertTrue(encoder.downloaded())
                self.assertEqual((self.directory / "onnx/model.onnx").read_bytes(), body)
                self.assertIn(f"/resolve/{semantic.REVISION}/onnx/model.onnx", get.call_args_list[-2].args[0])

    def test_network_errors_leave_no_partial_file(self):
        with patch.object(semantic.requests, "get", side_effect=requests.ConnectionError("secret-url")):
            with self.assertRaises(SemanticUnavailable) as raised:
                self.encoder().download()
        self.assertNotIn("secret-url", str(raised.exception))
        self.assertEqual(list(self.directory.rglob("*.part")), [])

    def test_unavailable_reasons(self):
        self.assertIn("procesador", self.encoder(machine="sparc").unavailable_reason())
        with patch.dict(sys.modules, {"onnxruntime": None}):
            self.assertIn("no está instalada", self.encoder().unavailable_reason())
        with patch.dict(sys.modules, FAKE_RUNTIME):
            self.assertIn("Falta descargar", self.encoder().unavailable_reason())
            for name, _ in self.encoder().files():
                (self.directory / name).parent.mkdir(parents=True, exist_ok=True)
                (self.directory / name).write_bytes(b"x")
            self.assertIsNone(self.encoder().unavailable_reason())
        self.assertNotEqual(self.encoder("x86_64").model_id, self.encoder("arm64").model_id)

    def test_encode_mean_pools_one_text_and_normalizes(self):
        fed = {}

        class Session:
            def get_inputs(self):
                return [types.SimpleNamespace(name="input_ids"), types.SimpleNamespace(name="attention_mask")]

            def run(self, outputs, feeds):
                fed.update(feeds)
                tokens = np.zeros((1, feeds["input_ids"].shape[1], semantic.DIMENSIONS), dtype=np.float32)
                tokens[0, :, 0] = 3.0
                tokens[0, 0, 1] = 4.0 * feeds["input_ids"].shape[1]
                return [tokens]

        encoder = self.encoder()
        encoder.session = Session()
        encoder.tokenizer = types.SimpleNamespace(encode=lambda text: [0, 5, 7] if text == "hola" else list(range(500)))
        vector = encoder.encode("hola")
        self.assertEqual(fed["input_ids"].tolist(), [[0, 3, 6, 8, 2]])
        self.assertNotIn("token_type_ids", fed)
        np.testing.assert_allclose(vector[:2], [0.6, 0.8], rtol=1e-6)
        self.assertEqual((vector.shape, vector.dtype), ((semantic.DIMENSIONS,), np.float32))
        encoder.encode("largo")
        self.assertEqual(fed["input_ids"].shape, (1, semantic.MAX_TOKENS))
        self.assertEqual(fed["input_ids"][0, -1], 2)

    def test_importing_the_app_does_not_load_the_model_runtime(self):
        loaded = subprocess.run(
            [sys.executable, "-c", "import sys, app, semantic; print('onnxruntime' in sys.modules, 'sentencepiece' in sys.modules)"],
            cwd=ROOT, capture_output=True, text=True, check=True,
        ).stdout.split()
        self.assertEqual(loaded, ["False", "False"])


if __name__ == "__main__":
    unittest.main()
