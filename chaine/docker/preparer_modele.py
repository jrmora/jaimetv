"""Prépare le modèle de PickFilm pendant le build de l'image Docker.

Télécharge les fichiers manquants depuis Hugging Face, puis vérifie l'empreinte SHA-256
de chaque fichier, y compris ceux fournis par le contexte de build (« modeles »).
Le build échoue si un fichier est absent ou différent de celui fixé dans semantic.py.
"""

import hashlib
import sys

from semantic import SemanticEncoder, SemanticUnavailable


def empreinte(chemin):
    calcul = hashlib.sha256()
    with chemin.open("rb") as fichier:
        for bloc in iter(lambda: fichier.read(1 << 20), b""):
            calcul.update(bloc)
    return calcul.hexdigest()


def main():
    encodeur = SemanticEncoder()
    try:
        encodeur.download()
    except SemanticUnavailable as erreur:
        print(f"Téléchargement impossible : {erreur}", file=sys.stderr)
        return 1
    for nom, attendue in encodeur.files():
        chemin = encodeur.directory / nom
        if empreinte(chemin) != attendue:
            print(f"Empreinte inattendue pour {nom}", file=sys.stderr)
            return 1
        print(f"Modèle vérifié : {nom}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
