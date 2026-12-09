#!/usr/bin/env bash
# ⑥ Docker Prod — déploie une image de PickFilm sur la VM Oracle (étape 5 de la chaîne).
#
# Installé à la main sur la VM, hors de tout dépôt (~/pickfilm-deploiement/deployer.sh) :
# GitHub Actions ne peut pas le modifier. Appelé par SSH avec une clé limitée à ce script
# dans ~/.ssh/authorized_keys :
#   command="/home/ubuntu/pickfilm-deploiement/deployer.sh",restrict ssh-ed25519 AAAA… pickfilm-deploiement
# La commande demandée arrive dans SSH_ORIGINAL_COMMAND ; seules deux sont acceptées :
#   deployer <sha>   déploie ghcr.io/jrmora/jaimetv:<sha> ; en cas d'échec, revient à l'état précédent
#   etat             affiche la version en service et les derniers déploiements
# Directement sur la VM (session SSH normale), en plus :
#   secours          arrête le conteneur et relance le service systemd (bouton Actualizar)
#
# Une seule version tourne à la fois : la VM (1 Gio) ne peut pas charger deux fois le modèle.
# La bascule coupe donc le service quelques secondes. Le catalogue est sauvegardé avant.
set -euo pipefail

DEPOT_IMAGE=${DEPOT_IMAGE:-ghcr.io/jrmora/jaimetv}
APPLICATION=${APPLICATION:-/home/ubuntu/catalogo-iptv}
SERVICE=${SERVICE:-catalogo-iptv}
CONTENEUR=${CONTENEUR:-pickfilm-prod}
PORT=${PORT:-5050}
UTILISATEUR=${UTILISATEUR:-$(id -u):$(id -g)}
ETAT=${ETAT:-$HOME/pickfilm-deploiement}
DELAI_SANTE=${DELAI_SANTE:-180}
SAUVEGARDES_GARDEES=${SAUVEGARDES_GARDEES:-3}
read -r -a DOCKER <<< "${DOCKER:-sudo -n docker}"
read -r -a SYSTEMCTL <<< "${SYSTEMCTL:-sudo -n systemctl}"
PRECEDENT="$CONTENEUR-precedent"
umask 077

journal() { printf '[%s] %s\n' "$(date -u +%H:%M:%S)" "$*"; }
echec() { journal "ÉCHEC : $*"; exit 1; }

version_en_service() {
  if "${DOCKER[@]}" container inspect "$CONTENEUR" >/dev/null 2>&1; then
    "${DOCKER[@]}" container inspect -f '{{index .Config.Labels "pickfilm.version"}}' "$CONTENEUR"
  elif "${SYSTEMCTL[@]}" is-active --quiet "$SERVICE"; then
    echo systemd
  else
    echo aucune
  fi
}

# /health doit répondre, avec la version attendue si elle est donnée, puis encore 15 s plus
# tard sans que Docker ait redémarré le conteneur (une erreur au premier vrai travail du
# serveur ferait sinon passer une image défectueuse).
attendre_sante() {
  local attendue=$1 conteneur=${2:-} fin=$((SECONDS + DELAI_SANTE)) reponse
  while [ "$SECONDS" -lt "$fin" ]; do
    # Docker relance en boucle un conteneur qui plante (--restart) : échec dès le premier redémarrage.
    if [ -n "$conteneur" ] && [ "$("${DOCKER[@]}" container inspect -f '{{.State.Status}} {{.RestartCount}}' "$conteneur" 2>/dev/null)" != "running 0" ]; then
      return 1
    fi
    reponse=$(curl -fsS --max-time 5 "http://127.0.0.1:$PORT/health" 2>/dev/null || true)
    if [[ "$reponse" == *'"ok"'* && ( -z "$attendue" || "$reponse" == *"\"$attendue\""* ) ]]; then
      [ -z "$conteneur" ] && return 0
      sleep 15
      reponse=$(curl -fsS --max-time 5 "http://127.0.0.1:$PORT/health" 2>/dev/null || true)
      [[ "$reponse" == *'"ok"'* ]] || return 1
      [ "$("${DOCKER[@]}" container inspect -f '{{.RestartCount}}' "$conteneur")" = 0 ]
      return
    fi
    sleep 2
  done
  return 1
}

sauvegarder_catalogue() {
  local version=$1 cible
  mkdir -p "$ETAT/sauvegardes"
  cible="$ETAT/sauvegardes/catalog-$(date -u +%Y%m%dT%H%M%SZ)-${version:0:12}.db"
  # API de sauvegarde de SQLite : copie cohérente, journal WAL compris.
  python3 -c "import sqlite3, sys; sqlite3.connect(sys.argv[1]).backup(sqlite3.connect(sys.argv[2]))" \
    "$APPLICATION/catalog.db" "$cible"
  journal "Catalogue sauvegardé : $cible ($(du -h "$cible" | cut -f1))"
  # shellcheck disable=SC2012 # noms de fichiers produits par ce script
  ls -1t "$ETAT"/sauvegardes/catalog-*.db | tail -n +"$((SAUVEGARDES_GARDEES + 1))" | while read -r ancienne; do
    rm -f "$ancienne"
  done
}

demarrer_conteneur() {
  local version=$1 montages=(-v "$APPLICATION:/donnees")
  # Configuration privée lue par l'application à côté de son code : montée en lecture seule.
  for fichier in config.local.json tmdb.local.json services.json; do
    if [ -f "$APPLICATION/$fichier" ]; then
      montages+=(-v "$APPLICATION/$fichier:/app/$fichier:ro")
    fi
  done
  "${DOCKER[@]}" run -d --name "$CONTENEUR" --restart unless-stopped --user "$UTILISATEUR" \
    -p "127.0.0.1:$PORT:5050" "${montages[@]}" \
    -e IPTV_AUTH_PATH=/donnees/auth.local.json \
    --label "pickfilm.version=$version" \
    --log-opt max-size=10m --log-opt max-file=3 \
    "$DEPOT_IMAGE:$version" >/dev/null
}

revenir() {
  local precedente=$1
  journal "Retour à l'état précédent ($precedente)"
  journal "--- Derniers journaux du conteneur refusé"
  "${DOCKER[@]}" logs --tail 40 "$CONTENEUR" 2>&1 || true
  journal "---"
  "${DOCKER[@]}" rm -f "$CONTENEUR" >/dev/null 2>&1 || true
  case "$precedente" in
    systemd) "${SYSTEMCTL[@]}" start "$SERVICE" ;;
    aucune) return 0 ;;
    *) "${DOCKER[@]}" rename "$PRECEDENT" "$CONTENEUR" && "${DOCKER[@]}" start "$CONTENEUR" >/dev/null ;;
  esac
  if attendre_sante ""; then
    journal "Version précédente rétablie et en bonne santé : $precedente"
  else
    journal "ATTENTION : la version précédente ne répond pas non plus ; intervention nécessaire."
  fi
}

garder_images() {
  local gardees=" $1 $2 " etiquette
  "${DOCKER[@]}" image ls "$DEPOT_IMAGE" --format '{{.Tag}}' | while read -r etiquette; do
    if [[ "$gardees" != *" $etiquette "* ]]; then
      "${DOCKER[@]}" image rm "$DEPOT_IMAGE:$etiquette" >/dev/null 2>&1 || true
    fi
  done
}

historique() { printf '%s %s -> %s : %s\n' "$(date -u +%FT%TZ)" "$1" "$2" "$3" >> "$ETAT/historique.log"; }

deployer() {
  local version=$1 precedente debut
  [[ "$version" =~ ^[0-9a-f]{40}$ ]] || echec "version invalide (SHA complet de 40 caractères attendu)"
  precedente=$(version_en_service)
  journal "Déploiement de $DEPOT_IMAGE:$version (en service : $precedente)"
  if [ "$precedente" = "$version" ]; then
    journal "Cette version est déjà en service."
    attendre_sante "$version" || echec "la version en service ne répond pas"
    return 0
  fi

  # Téléchargement pendant que l'ancienne version sert encore les utilisateurs.
  if ! "${DOCKER[@]}" image inspect "$DEPOT_IMAGE:$version" >/dev/null 2>&1; then
    "${DOCKER[@]}" pull -q "$DEPOT_IMAGE:$version" >/dev/null || echec "image introuvable dans le registre"
  fi
  journal "Image disponible : $("${DOCKER[@]}" image inspect -f '{{.Id}}' "$DEPOT_IMAGE:$version" | cut -c1-19)"

  debut=$SECONDS
  case "$precedente" in
    systemd) "${SYSTEMCTL[@]}" stop "$SERVICE" ;;
    aucune) ;;
    *) "${DOCKER[@]}" rm -f "$PRECEDENT" >/dev/null 2>&1 || true
       "${DOCKER[@]}" rename "$CONTENEUR" "$PRECEDENT"
       "${DOCKER[@]}" stop -t 30 "$PRECEDENT" >/dev/null ;;
  esac
  journal "Version précédente arrêtée"
  sauvegarder_catalogue "$precedente"

  if demarrer_conteneur "$version" && attendre_sante "$version" "$CONTENEUR"; then
    journal "Nouvelle version en bonne santé après $((SECONDS - debut)) s d'interruption"
    case "$precedente" in
      # Au redémarrage de la VM, c'est le conteneur (--restart) qui doit reprendre le port.
      systemd) "${SYSTEMCTL[@]}" disable "$SERVICE" 2>/dev/null ;;
      aucune) ;;
      *) "${DOCKER[@]}" rm -f "$PRECEDENT" >/dev/null ;;
    esac
    garder_images "$version" "$precedente"
    historique "$precedente" "$version" "réussi"
    journal "RÉUSSI : $version en production"
  else
    revenir "$precedente"
    historique "$precedente" "$version" "échec, retour à $precedente"
    echec "la nouvelle version n'a pas passé la vérification de santé"
  fi
}

secours() {
  local precedente
  journal "Retour au service systemd (déploiement de secours, bouton Actualizar)"
  precedente=$(version_en_service)
  "${DOCKER[@]}" rm -f "$CONTENEUR" "$PRECEDENT" >/dev/null 2>&1 || true
  "${SYSTEMCTL[@]}" enable "$SERVICE" 2>/dev/null
  "${SYSTEMCTL[@]}" start "$SERVICE"
  attendre_sante "" || echec "le service systemd ne répond pas"
  historique "$precedente" systemd "secours"
  journal "RÉUSSI : service systemd en marche"
}

etat() {
  journal "En service : $(version_en_service)"
  if [ -f "$ETAT/historique.log" ]; then
    tail -n 5 "$ETAT/historique.log"
  fi
}

mkdir -p "$ETAT"
if [ -n "${SSH_ORIGINAL_COMMAND+x}" ]; then
  # Appel par la clé de déploiement : uniquement les commandes prévues, jamais un shell.
  read -r -a commande <<< "$SSH_ORIGINAL_COMMAND"
  case "${commande[0]:-}" in
    deployer|etat) ;;
    *) echec "commande refusée : ${commande[0]:-vide}" ;;
  esac
else
  commande=("$@")
fi

# Un seul déploiement à la fois (flock n'existe pas sur macOS, où le script est testé).
if command -v flock >/dev/null; then
  exec 9>"$ETAT/verrou"
  flock -n 9 || echec "un déploiement est déjà en cours"
fi

case "${commande[0]:-}" in
  deployer) [ "${#commande[@]}" -eq 2 ] || echec "usage : deployer <sha>"; deployer "${commande[1]}" ;;
  etat) etat ;;
  secours) secours ;;
  *) echo "Usage : deployer.sh deployer <sha> | etat | secours" >&2; exit 2 ;;
esac
