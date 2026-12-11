#!/usr/bin/env bash
# ⑦ Evidently — exporte le journal des requêtes de production (étape 6 de la chaîne).
#
# Installé à la main sur la VM, hors de tout dépôt (~/pickfilm-deploiement/exporter_journal.sh).
# Appelé chaque jour par le workflow « Suivi de la production » avec une clé SSH limitée à ce
# script dans ~/.ssh/authorized_keys :
#   command="/home/ubuntu/pickfilm-deploiement/exporter_journal.sh",restrict ssh-ed25519 AAAA… pickfilm-suivi
# Seule commande acceptée : « exporter [jours] » (30 par défaut, 365 au plus).
# Lecture seule : écrit sur la sortie standard un JSON avec les requêtes de « Pick film with
# AI » (table pick_log) et les titres marqués « vu » ou ajoutés à « Ma liste » sur la même
# période (signal indirect de pertinence). Aucune donnée du fournisseur IPTV.
set -euo pipefail

CATALOGUE=${CATALOGUE:-/home/ubuntu/catalogo-iptv/catalog.db}

if [ -n "${SSH_ORIGINAL_COMMAND+x}" ]; then
  read -r -a commande <<< "$SSH_ORIGINAL_COMMAND"
else
  commande=("$@")
fi
[ "${commande[0]:-}" = exporter ] && [ "${#commande[@]}" -le 2 ] \
  || { echo "commande refusée (attendu : exporter [jours])" >&2; exit 1; }
jours=${commande[1]:-30}
[[ "$jours" =~ ^[0-9]{1,3}$ ]] && [ "$jours" -ge 1 ] && [ "$jours" -le 365 ] \
  || { echo "nombre de jours invalide (1 à 365)" >&2; exit 1; }

exec python3 - "$CATALOGUE" "$jours" <<'PYTHON'
import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone

chemin, jours = sys.argv[1], int(sys.argv[2])
debut = (datetime.now(timezone.utc) - timedelta(days=jours)).isoformat(timespec="seconds")
# mode=ro : aucune écriture, même accidentelle, dans le catalogue de production.
base = sqlite3.connect(f"file:{chemin}?mode=ro", uri=True)
colonnes = ("created_at", "prompt", "mode", "page", "language", "order_used", "filters", "total", "results",
            "error", "duration_ms")
journal = []
for ligne in base.execute(f"SELECT {', '.join(colonnes)} FROM pick_log WHERE created_at >= ? ORDER BY id", (debut,)):
    entree = dict(zip(colonnes, ligne))
    entree["filters"] = json.loads(entree["filters"]) if entree["filters"] else None
    entree["results"] = json.loads(entree["results"])
    journal.append(entree)
vus = [["movies", *ligne] for ligne in base.execute(
    "SELECT record_id, watched_at FROM watched_movies WHERE watched_at >= ?", (debut,))]
vus += [["series", *ligne] for ligne in base.execute(
    "SELECT record_id, watched_at FROM watched_series WHERE watched_at >= ?", (debut,))]
liste = [list(ligne) for ligne in base.execute(
    "SELECT kind, record_id, saved_at FROM watchlist WHERE saved_at >= ?", (debut,))]
json.dump({"version": 1, "exporte_le": datetime.now(timezone.utc).isoformat(timespec="seconds"), "jours": jours,
           "journal": journal, "vus": vus, "liste": liste}, sys.stdout, ensure_ascii=False)
PYTHON
