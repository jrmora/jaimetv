"""Serveur local de la page d'annotation : chaque décision est écrite immédiatement sur le disque.

Usage : python -m chaine.evaluation.serveur_annotation  puis ouvrir http://127.0.0.1:8765/
Lit donnees/evaluation/annotation.html (generer_candidats) et enregistre
donnees/evaluation/jugements.json à chaque changement. N'écoute que sur 127.0.0.1.
"""

import json
import os
import sys
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from chaine.evaluation.catalogue_fige import DONNEES

DOSSIER = DONNEES / "evaluation"
PAGE = DOSSIER / "annotation.html"
JUGEMENTS = DOSSIER / "jugements.json"
PORT = 8765
TAILLE_MAXIMALE = 2_000_000


class Gestionnaire(BaseHTTPRequestHandler):
    def repondre(self, code, contenu, type_contenu):
        self.send_response(code)
        self.send_header("Content-Type", type_contenu)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(contenu)

    def do_GET(self):
        if self.path == "/":
            self.repondre(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        elif self.path == "/jugements":
            contenu = JUGEMENTS.read_bytes() if JUGEMENTS.exists() else b"{}"
            self.repondre(200, contenu, "application/json")
        else:
            self.repondre(404, b"", "text/plain")

    def do_POST(self):
        longueur = int(self.headers.get("Content-Length", 0))
        if self.path != "/jugements" or not 0 < longueur <= TAILLE_MAXIMALE:
            self.repondre(400, b"", "text/plain")
            return
        try:
            contenu = json.loads(self.rfile.read(longueur))
            if not isinstance(contenu.get("jugements"), dict):
                raise ValueError
        except ValueError:
            self.repondre(400, b"", "text/plain")
            return
        # La page peut ne contenir que quelques requêtes : les jugements des autres sont conservés.
        if JUGEMENTS.exists():
            precedent = json.loads(JUGEMENTS.read_text(encoding="utf-8"))
            contenu["jugements"] = {**precedent.get("jugements", {}), **contenu["jugements"]}
        # Écriture atomique : un arrêt brutal ne laisse jamais un fichier à moitié écrit.
        descripteur, temporaire = tempfile.mkstemp(dir=DOSSIER, suffix=".json")
        with os.fdopen(descripteur, "w", encoding="utf-8") as fichier:
            json.dump(contenu, fichier, ensure_ascii=False, indent=1)
            fichier.write("\n")
        os.replace(temporaire, JUGEMENTS)
        self.repondre(204, b"", "text/plain")

    def log_message(self, format, *args):
        pass


def main():
    if not PAGE.exists():
        print("Page absente : lancer d'abord python -m chaine.evaluation.generer_candidats", file=sys.stderr)
        return 1
    print(f"Annotation : http://127.0.0.1:{PORT}/  (décisions enregistrées dans {JUGEMENTS})")
    ThreadingHTTPServer(("127.0.0.1", PORT), Gestionnaire).serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
