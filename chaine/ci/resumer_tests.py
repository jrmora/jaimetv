"""Résume la sortie d'une suite de tests dans le résumé de l'exécution GitHub Actions.

Usage : python chaine/ci/resumer_tests.py "Tests Python 3.14" resultat-tests.txt

Reconnaît la sortie de unittest (« Ran 200 tests », « OK », « FAILED ») et celle de
node --test (« # pass 42 », « # fail 0 »). Écrit une ligne de tableau Markdown dans le
fichier désigné par GITHUB_STEP_SUMMARY (ou sur la sortie standard en local) et la liste
des tests en échec.
"""

import os
import re
import sys
from pathlib import Path


def analyser(texte):
    """Retourne (réussi, nombre de tests, détail, tests en échec)."""
    # Python 3.14 colore « OK » et « FAILED » même quand la sortie est redirigée.
    texte = re.sub(r"\x1b\[[0-9;]*m", "", texte)
    unittest_total = re.search(r"^Ran (\d+) tests? in ([\d.]+)s", texte, re.MULTILINE)
    if unittest_total:
        echecs = re.findall(r"^(?:FAIL|ERROR): (\S+)", texte, re.MULTILINE)
        reussi = re.search(r"^OK\b", texte, re.MULTILINE) is not None
        verdict = re.search(r"^(OK.*|FAILED.*)$", texte, re.MULTILINE)
        detail = f"{verdict.group(1) if verdict else 'sans verdict'} en {unittest_total.group(2)} s"
        return reussi, int(unittest_total.group(1)), detail, echecs
    node_reussis = re.search(r"^# pass (\d+)", texte, re.MULTILINE)
    node_echecs = re.search(r"^# fail (\d+)", texte, re.MULTILINE)
    if node_reussis and node_echecs:
        echecs = re.findall(r"^not ok \d+ - (.+)$", texte, re.MULTILINE)
        total = int(node_reussis.group(1)) + int(node_echecs.group(1))
        return node_echecs.group(1) == "0", total, f"{node_echecs.group(1)} en échec", echecs
    return False, 0, "sortie non reconnue (la suite n'a peut-être pas démarré)", []


def main():
    titre, fichier = sys.argv[1], Path(sys.argv[2])
    texte = fichier.read_text(encoding="utf-8", errors="replace") if fichier.exists() else ""
    reussi, total, detail, echecs = analyser(texte)
    lignes = [
        f"### {titre}",
        "",
        "| Statut | Tests | Détail |",
        "|---|---|---|",
        f"| {'✅ réussi' if reussi else '❌ échec'} | {total} | {detail} |",
        "",
    ]
    if echecs:
        lignes += ["Tests en échec :", "", *[f"- `{nom}`" for nom in echecs], ""]
    resume = os.environ.get("GITHUB_STEP_SUMMARY")
    if resume:
        with open(resume, "a", encoding="utf-8") as sortie:
            sortie.write("\n".join(lignes) + "\n")
    else:
        print("\n".join(lignes))
    return 0


if __name__ == "__main__":
    sys.exit(main())
