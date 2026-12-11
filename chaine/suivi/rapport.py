"""Rapport de suivi de la production (étape 6 de la chaîne, composante ⑦ Evidently).

Compare les requêtes de production (journal pick_log exporté de la VM) aux requêtes du jeu
d'évaluation avec un rapport de dérive Evidently, et calcule des indicateurs de service
(latence, requêtes sans résultat, erreurs, signal indirect de pertinence). Écrit un site
statique pour GitHub Pages : index.html (résumé) et derive.html (rapport Evidently).

Usage : python -m chaine.suivi.rapport --journal journal.json --site site
Le journal brut n'est ni écrit ni publié : seules les caractéristiques et les indicateurs le sont.
"""

import argparse
import html
import json
import os
import sys
import warnings
from datetime import datetime, timezone
from pathlib import Path

from chaine.evaluation import metriques
from chaine.evaluation.catalogue_fige import DONNEES, FICHIER_CATALOGUE, charger
from chaine.suivi import caracteristiques

# Dérive du jeu de données : au moins la moitié des colonnes ont dérivé (seuil par défaut d'Evidently).
SEUIL_DERIVE = 0.5
# En dessous, les tests statistiques ne disent rien d'utile : le rapport est publié sans alerte.
MINIMUM_REQUETES = 10
DEPOT = "https://github.com/jrmora/jaimetv"


def indicateurs(export):
    """Indicateurs de service sur les premières pages ; le signal indirect compte les requêtes IA dont
    au moins un titre affiché a ensuite été marqué « vu » ou ajouté à « Ma liste »."""
    requetes = [entree for entree in export["journal"] if entree["page"] == 1]
    ia = [entree for entree in requetes if entree["mode"] == "ai"]
    marques = {}
    for kind, record_id, moment in export["vus"] + export["liste"]:
        marques.setdefault((kind, str(record_id)), []).append(moment)

    def suivie(entree):
        return any(moment > entree["created_at"] for kind, record_id, *_ in entree["results"]
                   for moment in marques.get((kind, str(record_id)), ()))

    avec_resultats = [entree for entree in ia if entree["results"]]
    par_parecido = [entree for entree in ia if entree["order_used"] == "similar" and entree["results"]]

    def part(nombre, total):
        return nombre / total if total else None

    durees = [entree["duration_ms"] for entree in requetes]
    return {
        "requetes": len(requetes),
        "part_ia": part(len(ia), len(requetes)),
        "part_modele": part(sum(entree["order_used"] == "similar" for entree in ia), len(ia)),
        "sans_resultat": part(sum(entree["total"] == 0 for entree in requetes), len(requetes)),
        "erreurs": part(sum(bool(entree["error"]) for entree in requetes), len(requetes)),
        "latence_mediane_ms": metriques.centile(durees, 50) if durees else None,
        "latence_p95_ms": metriques.centile(durees, 95) if durees else None,
        "score_premier": (sum(entree["results"][0][3] for entree in par_parecido) / len(par_parecido)
                          if par_parecido else None),
        "signal_indirect": part(sum(suivie(entree) for entree in avec_resultats), len(avec_resultats)),
    }


def colonnes_derivees(mesures):
    """Part des colonnes en dérive et leurs noms, d'après les métriques d'un rapport Evidently.
    Le nom d'une métrique ValueDrift donne la méthode et son seuil : pour une p-value, dérive si la
    valeur est sous le seuil ; pour une distance (Wasserstein, grands échantillons), si elle l'atteint."""
    part, derivees = 0.0, []
    for mesure in mesures:
        nom, valeur = mesure.get("metric_name", ""), mesure.get("value")
        if nom.startswith("DriftedColumnsCount"):
            part = valeur["share"]
        elif nom.startswith("ValueDrift("):
            parametres = dict(element.split("=", 1) for element in nom[len("ValueDrift("):-1].split(","))
            seuil = float(parametres["threshold"])
            if valeur < seuil if "p_value" in parametres["method"] else valeur >= seuil:
                derivees.append(parametres["column"])
    return part, derivees


def rapport_derive(lignes_reference, lignes_production, chemin_html):
    """Rapport Evidently (DataDriftPreset) ; retourne (part des colonnes en dérive, colonnes en dérive)."""
    import pandas as pd
    from evidently import DataDefinition, Dataset, Report
    from evidently.presets import DataDriftPreset

    definition = DataDefinition(numerical_columns=list(caracteristiques.NUMERIQUES),
                                categorical_columns=list(caracteristiques.CATEGORIELLES))

    def jeu(lignes):
        return Dataset.from_pandas(pd.DataFrame(lignes), data_definition=definition)

    with warnings.catch_warnings():
        # Une catégorie absente de la référence fait diviser scipy par zéro (khi-deux) : le test reste valable.
        warnings.simplefilter("ignore", RuntimeWarning)
        instantane = Report([DataDriftPreset(drift_share=SEUIL_DERIVE)]).run(jeu(lignes_production), jeu(lignes_reference))
    instantane.save_html(str(chemin_html))
    return colonnes_derivees(instantane.dict()["metrics"])


def verdict(nombre, part):
    if nombre < MINIMUM_REQUETES:
        return "données insuffisantes", False
    return ("dérive détectée", True) if part >= SEUIL_DERIVE else ("pas de dérive", False)


def formater(valeur, pourcentage=False, unite=""):
    if valeur is None:
        return "—"
    return f"{valeur:.0%}" if pourcentage else f"{valeur:.{0 if unite else 2}f}{unite}"


def lignes_indicateurs(mesures):
    return [
        ("Requêtes (premières pages)", str(mesures["requetes"])),
        ("Part traitée par l'IA", formater(mesures["part_ia"], True)),
        ("Requêtes IA classées par le modèle (« por parecido »)", formater(mesures["part_modele"], True)),
        ("Requêtes sans résultat", formater(mesures["sans_resultat"], True)),
        ("Requêtes en erreur (modèle indisponible)", formater(mesures["erreurs"], True)),
        ("Latence médiane", formater(mesures["latence_mediane_ms"], unite=" ms")),
        ("Latence p95", formater(mesures["latence_p95_ms"], unite=" ms")),
        ("Score moyen du premier titre", formater(mesures["score_premier"])),
        ("Signal indirect : un titre proposé vu ou mis dans « Ma liste » ensuite", formater(mesures["signal_indirect"], True)),
    ]


def resume_markdown(contexte, mesures):
    lignes = [f"## Suivi de la production — {contexte['verdict']}", "",
              f"{contexte['periode']} · {mesures['requetes']} requêtes comparées aux {contexte['reference']} "
              f"requêtes du jeu d'évaluation · colonnes en dérive : {contexte['part']:.0%} "
              f"({', '.join(contexte['derivees']) or 'aucune'})", "",
              "| Indicateur | Valeur |", "|---|---|"]
    lignes += [f"| {nom} | {valeur} |" for nom, valeur in lignes_indicateurs(mesures)]
    return "\n".join(lignes) + "\n"


def page_index(contexte, mesures):
    e = html.escape
    lignes = "".join(f"<tr><td>{e(nom)}</td><td>{e(valeur)}</td></tr>" for nom, valeur in lignes_indicateurs(mesures))
    derivees = ", ".join(contexte["derivees"]) or "aucune"
    return f"""<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>PickFilm — suivi de la production</title>
<style>body{{font-family:system-ui,sans-serif;max-width:860px;margin:2rem auto;padding:0 1rem;line-height:1.5}}
table{{border-collapse:collapse;width:100%}}td,th{{border-bottom:1px solid #ccc;padding:.4rem;text-align:left}}
.verdict{{font-size:1.3rem;font-weight:600}}.muted{{color:#666}}</style></head>
<body>
<h1>PickFilm — suivi de la production</h1>
<p class="muted">Chaîne CI/CD, composante ⑦ (Evidently) · généré le {e(contexte['genere'])} · commit {e(contexte['commit'][:7])}</p>
<p class="verdict">{e(contexte['verdict'].capitalize())}</p>
<p>{e(contexte['periode'])} : {mesures['requetes']} requêtes de « Pick film with AI » comparées aux
{contexte['reference']} requêtes du jeu d'évaluation. Colonnes en dérive : {contexte['part']:.0%}
({e(derivees)}) ; seuil d'alerte : {SEUIL_DERIVE:.0%}, à partir de {MINIMUM_REQUETES} requêtes.</p>
<p><a href="derive.html">Rapport de dérive Evidently (détail par colonne)</a></p>
<h2>Indicateurs de service</h2>
<table><tbody>{lignes}</tbody></table>
<p class="muted">Le texte des requêtes n'est pas publié : seules des caractéristiques (longueur, intention,
filtres compris) et des indicateurs agrégés le sont. Documentation :
<a href="{DEPOT}/blob/main/docs/chaine-cicd/07-evidently.md">07-evidently.md</a>.</p>
</body></html>
"""


def main(arguments=None):
    analyseur = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analyseur.add_argument("--journal", type=Path, required=True, help="Export de exporter_journal.sh")
    analyseur.add_argument("--site", type=Path, default=Path("site"))
    analyseur.add_argument("--catalogue", type=Path, default=FICHIER_CATALOGUE)
    analyseur.add_argument("--requetes", type=Path, default=DONNEES / "evaluation" / "requetes.json")
    analyseur.add_argument("--resume", type=Path, help="Écrire aussi le résumé Markdown dans ce fichier")
    options = analyseur.parse_args(arguments)

    export = json.loads(options.journal.read_text(encoding="utf-8"))
    plateformes = sorted({nom for titre in charger(options.catalogue)["titres"] for nom in titre["providers"]})
    lignes_reference = caracteristiques.reference(options.requetes, plateformes)
    lignes_production = caracteristiques.production(export)
    mesures = indicateurs(export)

    options.site.mkdir(parents=True, exist_ok=True)
    part, derivees = (rapport_derive(lignes_reference, lignes_production, options.site / "derive.html")
                      if lignes_production else (0.0, []))
    texte, alerte = verdict(len(lignes_production), part)
    contexte = {"verdict": texte, "part": part, "derivees": derivees, "reference": len(lignes_reference),
                "periode": f"{export['jours']} derniers jours",
                "genere": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                "commit": os.environ.get("GITHUB_SHA", "local")}
    (options.site / "index.html").write_text(page_index(contexte, mesures), encoding="utf-8")
    (options.site / "indicateurs.json").write_text(
        json.dumps({**contexte, "indicateurs": mesures}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    resume = resume_markdown(contexte, mesures)
    print(resume)
    if options.resume:
        options.resume.write_text(resume, encoding="utf-8")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fichier:
            fichier.write(resume)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fichier:
            fichier.write(f"alerte={'oui' if alerte else 'non'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
