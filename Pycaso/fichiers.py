"""Noms de fichiers de sortie qui n'écrasent jamais un fichier existant.

    from Pycaso.fichiers import chemin_libre
    fig.savefig(chemin_libre(dossier / "Pression_Uz.svg"))

Si Pression_Uz.svg existe déjà : Pression_Uz_0001.svg, puis Pression_Uz_0002.svg, etc.
Utilisé pour les figures (.svg) et les tableaux de résultats (.txt). Pas pour les fichiers relus par les
étapes suivantes (X3d.txt, Y3d.txt, Z3d.txt, Lp_final.npy...), qui doivent garder leur nom.

Exception : rien n'est dédoublé dans un dossier d'étalonnage (results_calib / Results_Calib, ou un de
ses sous-dossiers) : les fichiers y gardent leur nom et sont remplacés, comme avant.
"""
from pathlib import Path

DOSSIERS_SANS_DOUBLON = ("results_calib",)        # comparés sans tenir compte des majuscules


def chemin_libre(chemin):
    """chemin s'il n'existe pas encore (ou s'il est dans results_calib) ; sinon le même nom suivi de
    _0001, _0002... (premier libre)."""
    p = Path(chemin)
    if not p.exists() or any(partie.lower() in DOSSIERS_SANS_DOUBLON for partie in p.parts):
        return p
    k = 1
    while True:
        q = p.with_name(f"{p.stem}_{k:04d}{p.suffix}")
        if not q.exists():
            return q
        k += 1
