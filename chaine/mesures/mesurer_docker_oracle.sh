#!/usr/bin/env bash
# Mesure de la mémoire de PickFilm sous Docker sur la VM Oracle (étape 0 de la chaîne).
#
# À lancer sur la VM, depuis un clone de la branche (jamais dans le dépôt de déploiement) :
#   bash chaine/mesures/mesurer_docker_oracle.sh
#
# Le service de production est arrêté pendant la mesure (quelques minutes) puis relancé,
# même en cas d'erreur. Le conteneur travaille sur une copie du catalogue : le catalogue
# de production n'est jamais modifié. Le rapport est écrit dans ~/mesure-docker-*.txt.
set -euo pipefail

APPLICATION=/home/ubuntu/catalogo-iptv
SERVICE=catalogo-iptv
IMAGE=pickfilm:mesure
CONTENEUR=pickfilm-mesure
PORT=5091
DOSSIER=$(mktemp -d /tmp/pickfilm-mesure.XXXXXX)
PAGE=$(mktemp /tmp/pickfilm-page.XXXXXX)
RAPPORT="$HOME/mesure-docker-$(date +%Y%m%d-%H%M).txt"
trap 'sudo rm -rf "$DOSSIER" "$PAGE"' EXIT

journal() { echo "$*" | tee -a "$RAPPORT"; }

memoire() {
  journal ""
  journal "=== $1"
  free -m | tee -a "$RAPPORT"
  for motif in gunicorn dockerd containerd containerd-shim; do
    ps -eo rss=,comm= | awk -v motif="$motif" '$2 == motif {total += $1}
      END {if (total) printf "RSS %-16s %6.0f Mio\n", motif, total / 1024}' | tee -a "$RAPPORT"
  done
}

remettre_en_service() {
  sudo docker rm -f "$CONTENEUR" >/dev/null 2>&1 || true
  sudo systemctl start "$SERVICE"
  sudo rm -rf "$DOSSIER" "$PAGE"
  journal ""
  journal "Service $SERVICE relancé : $(systemctl is-active "$SERVICE")"
  journal "Rapport : $RAPPORT"
}

if ! command -v docker >/dev/null; then
  echo "Docker n'est pas installé. Installation : sudo apt-get install -y docker.io docker-buildx" >&2
  exit 1
fi

journal "Mesure Docker de PickFilm — $(date -Is) — commit $(git rev-parse --short HEAD)"
memoire "Avant : service systemd en marche, démon Docker démarré"

journal ""
journal "=== Construction de l'image (modèle repris de $APPLICATION/models, vérifié par SHA-256)"
sudo docker build --build-context modeles="$APPLICATION/models" -t "$IMAGE" . 2>&1 | tail -n 3 | tee -a "$RAPPORT"
sudo docker image ls "$IMAGE" --format "Image {{.Repository}}:{{.Tag}} : {{.Size}}" | tee -a "$RAPPORT"

# Copie cohérente du catalogue (API de sauvegarde SQLite), lisible par l'utilisateur du conteneur.
python3 -c "import sqlite3, sys; sqlite3.connect(sys.argv[1]).backup(sqlite3.connect(sys.argv[2]))" \
  "$APPLICATION/catalog.db" "$DOSSIER/catalog.db"
sudo chown -R 10001 "$DOSSIER"

trap remettre_en_service EXIT
sudo systemctl stop "$SERVICE"
memoire "Service arrêté : démon Docker seul"

sudo docker run -d --name "$CONTENEUR" -p "127.0.0.1:$PORT:5050" -v "$DOSSIER:/donnees" "$IMAGE" >/dev/null
etat=starting
for _ in $(seq 1 60); do
  etat=$(sudo docker inspect -f '{{.State.Health.Status}}' "$CONTENEUR")
  [ "$etat" = healthy ] && break
  sleep 2
done
journal ""
journal "=== Conteneur : $etat"

for requete in "comedias+de+navidad" "parecido+a+shrek" "una+pelicula+de+misterio+con+un+ambiente+oscuro"; do
  resultat=$(curl -s -o "$PAGE" -w "%{http_code} %{time_total}" "http://127.0.0.1:$PORT/pick?q=$requete")
  cartes=$(grep -c 'class="catalog-card' "$PAGE" || true)
  journal "Requête $requete : HTTP ${resultat% *}, ${resultat#* } s, $cartes cartes"
done

journal ""
journal "=== Derniers journaux du conteneur"
sudo docker logs --tail 30 "$CONTENEUR" 2>&1 | tee -a "$RAPPORT"

memoire "Conteneur démarré, modèle chargé, trois requêtes IA"
sudo docker stats --no-stream --format "docker stats {{.Name}} : {{.MemUsage}}" "$CONTENEUR" | tee -a "$RAPPORT"
sudo docker exec "$CONTENEUR" sh -c 'for p in /proc/[0-9]*; do
    h=$(grep VmHWM "$p/status" 2>/dev/null | tr -s " " | cut -d" " -f2)
    [ -n "$h" ] && echo "Pic du processus ${p#/proc/} : $((h / 1024)) Mio"
  done' | tee -a "$RAPPORT"
