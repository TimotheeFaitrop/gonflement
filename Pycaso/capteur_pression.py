"""Lecture des fichiers du capteur de pression : data_ali.txt (Alicat, Crappy) ou gaz.csv (Keller + débitmètre).

Deux formats sont reconnus :

  - data_ali.txt : enregistré par Crappy (Recorder du débitmètre Alicat), séparateur « , », une ligne
    d'en-tête ; colonnes t(s), press, débit volumique, débit massique. Les colonnes et le séparateur
    sont réglables (voir PressionUz).

  - gaz.csv : séparateur « ; », une ligne d'en-tête, colonnes repérées par leur nom :
        time_iso                 date et heure (non utilisée : le temps est t_s)
        t_s                      temps (s) depuis le début de l'enregistrement
        flow_mln_min             débit (mL normaux / min)
        flow_setpoint_mln_min    consigne de débit
        pressure_barg, pressure_setpoint_barg
        keller_bar               pression sous le dôme (bar) : c'est la pression utilisée
        keller_temperature_C
    Un fichier est lu dans ce format si son nom finit par « gaz.csv » (gaz.csv, essai1_gaz.csv...)
    ou si son en-tête contient la colonne keller_bar (gaz_Copie.csv...). La pression est convertie
    de bar dans l'unité demandée (mbar par défaut, comme data_ali.txt).

Recherche du fichier dans le dossier d'un essai (fichier_capteur) : data_ali.txt s'il existe, sinon
gaz.csv, sinon un autre *gaz*.csv.
"""
import csv
from pathlib import Path

import numpy as np

FICHIER_ALI = "data_ali.txt"
FICHIER_GAZ = "gaz.csv"

# colonnes de gaz.csv
GAZ_SEPARATEUR = ";"
GAZ_TEMPS = "t_s"
GAZ_PRESSION = "keller_bar"
GAZ_DEBIT = "flow_mln_min"
GAZ_UNITE_DEBIT = "mLn/min"

# facteur vers le pascal (mêmes clés que Courbure.UNITES_PRESSION)
UNITES_PRESSION = {"Pa": 1.0, "hPa": 100.0, "kPa": 1e3, "MPa": 1e6, "mbar": 100.0, "bar": 1e5,
                   "psi": 6894.757, "mmHg": 133.322}


def _entete(chemin):
    with open(chemin, encoding="utf-8-sig", errors="replace") as fh:
        return fh.readline().strip()


def est_fichier_gaz(chemin):
    """Vrai si le fichier est au format gaz.csv (nom en …gaz.csv, ou colonne keller_bar dans l'en-tête)."""
    chemin = Path(chemin)
    if chemin.name.lower().endswith(FICHIER_GAZ):
        return True
    if chemin.suffix.lower() != ".csv" or not chemin.is_file():
        return False
    try:
        return GAZ_PRESSION in [c.strip() for c in _entete(chemin).split(GAZ_SEPARATEUR)]
    except OSError:
        return False


def fichier_capteur(dossier):
    """Fichier du capteur d'un essai : data_ali.txt, sinon gaz.csv, sinon un autre *gaz*.csv ; None si aucun."""
    if not dossier:
        return None
    d = Path(dossier)
    if (d / FICHIER_ALI).is_file():
        return d / FICHIER_ALI
    if (d / FICHIER_GAZ).is_file():
        return d / FICHIER_GAZ
    if d.is_dir():
        autres = sorted(f for f in d.glob("*.csv") if "gaz" in f.name.lower() and est_fichier_gaz(f))
        if autres:
            return autres[0]
    return None


def fichier_capteur_essai(dossier, version=""):
    """Pour les anciens scripts : data_ali{version}.txt, sinon gaz{version}.csv, sinon fichier_capteur(dossier).

    Lève FileNotFoundError si aucun fichier du capteur n'est trouvé.
    """
    d = Path(dossier)
    for nom in (f"data_ali{version}.txt", f"gaz{version}.csv"):
        if (d / nom).is_file():
            return d / nom
    f = fichier_capteur(d)
    if f is None:
        raise FileNotFoundError(f"Ni data_ali{version}.txt ni gaz{version}.csv dans {d}")
    return f


def nom_capteur_par_defaut(dossier):
    """Nom du fichier à proposer pour un essai : celui trouvé par fichier_capteur, sinon data_ali.txt."""
    f = fichier_capteur(dossier)
    return f.name if f is not None else FICHIER_ALI


def _nombre(texte):
    """Nombre lu dans une cellule ; virgule décimale acceptée ; NaN si vide ou illisible."""
    try:
        return float(texte.strip().replace(",", "."))
    except (ValueError, AttributeError):
        return float("nan")


def lire_gaz(chemin, unite_pression="mbar"):
    """Lit un fichier gaz.csv.

    Renvoie un dict : "t" (s), "pression" (keller_bar convertie dans unite_pression), "debit" (mL normaux/min,
    absent si la colonne manque), "noms" : nom de chaque grandeur pour les légendes. Les mesures ne sont pas
    triées ; les lignes sans temps ou sans pression sont ignorées.
    """
    if unite_pression not in UNITES_PRESSION:
        raise ValueError(f"unité de pression {unite_pression!r} inconnue pour convertir keller_bar "
                         f"(choix : {', '.join(UNITES_PRESSION)})")
    facteur = UNITES_PRESSION["bar"] / UNITES_PRESSION[unite_pression]
    with open(chemin, encoding="utf-8-sig", errors="replace", newline="") as fh:
        lignes = csv.reader(fh, delimiter=GAZ_SEPARATEUR)
        entete = [c.strip() for c in next(lignes, [])]
        manquantes = [c for c in (GAZ_TEMPS, GAZ_PRESSION) if c not in entete]
        if manquantes:
            raise ValueError(f"{Path(chemin).name} : colonne(s) {', '.join(manquantes)} absente(s) de l'en-tête "
                             f"(format gaz.csv, séparateur « {GAZ_SEPARATEUR} »)")
        it, ip = entete.index(GAZ_TEMPS), entete.index(GAZ_PRESSION)
        iq = entete.index(GAZ_DEBIT) if GAZ_DEBIT in entete else None
        t, p, q = [], [], []
        for ligne in lignes:
            if len(ligne) <= max(it, ip):
                continue                                      # ligne vide ou incomplète
            t.append(_nombre(ligne[it]))
            p.append(_nombre(ligne[ip]))
            q.append(_nombre(ligne[iq]) if iq is not None and iq < len(ligne) else float("nan"))
    t, p, q = np.array(t), np.array(p) * facteur, np.array(q)
    ok = np.isfinite(t) & np.isfinite(p)
    if not ok.any():
        raise ValueError(f"{Path(chemin).name} : aucune mesure lisible")
    res = {"t": t[ok], "pression": p[ok],
           "noms": {"pression": "Pression sous le dôme"}}
    if iq is not None:
        res["debit"] = q[ok]
        res["noms"]["debit"] = f"Débit ({GAZ_UNITE_DEBIT})"
    return res


def lire_temps_pression(chemin, unite_pression="mbar"):
    """(temps, pression) bruts d'un fichier du capteur, dans l'ordre du fichier, quel que soit son format.

    data_ali.txt : colonnes 0 et 1, séparateur « , », une ligne d'en-tête (pression telle qu'enregistrée).
    gaz.csv : t_s et keller_bar convertie dans unite_pression (mbar par défaut).
    """
    if est_fichier_gaz(chemin):
        g = lire_gaz(chemin, unite_pression)
        return g["t"], g["pression"]
    d = np.loadtxt(chemin, delimiter=",", skiprows=1, ndmin=2)
    return d[:, 0], d[:, 1]