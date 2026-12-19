"""Actualiser la démonstration de prévision avec une seule commande."""
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]


def main():
    steps = (
        ("Vérifier les données et calculer les prévisions",
         "forecast_verified_demo.py"),
        ("Évaluer le modèle sur la journée de comparaison",
         "evaluate_forecast_demo.py"),
        ("Actualiser le graphique, la marge et l’état de l’alerte",
         "render_demo_forecast.py"),
        ("Vérifier si une notification est autorisée, sans envoyer",
         "dispatch_forecast_notification.py"),
    )

    for label, filename in steps:
        print("\n" + label, flush=True)
        subprocess.run(
            [sys.executable, str(ROOT / "checks" / filename)],
            cwd=ROOT,
            check=True,
        )

    print("\nDémonstration actualisée.")
    print("La période prévue dépend des dernières données du corpus.")
    print("Aucune notification envoyée.")


if __name__ == "__main__":
    main()
