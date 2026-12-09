# Image unique de PickFilm : application + modèle (voir docs/chaine-cicd/05-docker-dev.md).
# La même image est testée dans Docker Dev puis promue telle quelle en production.

# Fichiers du modèle déjà téléchargés (optionnel) : vide par défaut, remplacé par
# « docker build --build-context modeles=models . » quand le réseau bloque Hugging Face.
FROM scratch AS modeles

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    IPTV_MODEL_DIR=/app/models \
    IPTV_DB_PATH=/donnees/catalog.db

WORKDIR /app

COPY requirements.txt ./
RUN pip install -r requirements.txt "gunicorn>=23,<24"

# Le modèle est téléchargé au build et vérifié par son empreinte SHA-256 (semantic.py) :
# l'image contient exactement le modèle évalué. Couche séparée pour profiter du cache.
COPY semantic.py i18n.py ./
COPY chaine/docker/preparer_modele.py ./chaine/docker/
# Lecture pour tous dès la copie : les fichiers fournis par le contexte « modeles » gardent
# sinon leurs permissions d'origine (réservées au propriétaire sur la VM). Un chmod dans une
# couche suivante dupliquerait le modèle (≈ 120 Mo) dans l'image.
COPY --from=modeles --chmod=755 / ./models/
RUN PYTHONPATH=/app python chaine/docker/preparer_modele.py

COPY . .

RUN useradd --uid 10001 --no-create-home pickfilm \
    && mkdir -p /donnees \
    && chown pickfilm /donnees
USER pickfilm

# Commit de l'image, renvoyé par /health : le déploiement vérifie ainsi la version en service.
# En dernier pour ne pas invalider le cache des couches précédentes à chaque commit.
ARG PICKFILM_VERSION=locale
ENV PICKFILM_VERSION=$PICKFILM_VERSION

EXPOSE 5050
VOLUME ["/donnees"]

# /health répond sans authentification ni requête SQL : une page du catalogue peut prendre
# plusieurs secondes sur la VM et ferait échouer la vérification à tort.
HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5050/health', timeout=8)"

CMD ["gunicorn", "--workers", "1", "--threads", "4", "--bind", "0.0.0.0:5050", "app:create_app()"]
