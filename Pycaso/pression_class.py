"""Pression en fonction du déplacement hors plan maximal Uz max, image par image.

Remplace getuzpress.py. Pour chaque image de la reconstruction :
  - Uz max = plus grand déplacement hors plan des taches (z − z de l'image de référence),
    ou un centile élevé pour ne pas dépendre d'une seule tache ;
  - temps de l'image = lu dans son nom (000012_4.567.tiff -> 4.567 s), dans video_extenso_left ;
  - pression = celle du capteur (data_ali.txt : temps, pression) au temps de l'image, interpolée
    linéairement entre les deux mesures qui l'encadrent (ou mesure la plus proche), relative à la
    première mesure si demandé. Si les deux horloges ne partent pas du même instant, decalage_temps
    les recale : temps capteur = temps image + decalage_temps.

  - déformation de Green-Lagrange E (classe Deformation, par rapport à l'image 0) en un point de mesure :
    Exx, Eyy, Ezz. Le point est une tache (point_centre, choisie sur la photo avec point_gui), par défaut
    celle qui est la plus proche du centre de la zone initiale.

  - au même point : élongations principales dans le plan λ1, λ2 (tenseur C du nœud), courbures principales
    κ1, κ2 et rayon R = 2/(κ1+κ2) (paraboloïde ajusté sur les taches à moins de rayon_pole mm, au moins
    MIN_TACHES_COURBURE), contrainte τ = p R λ / (2 h0) si h0 est donnée ; pole.txt, Pole.svg,
    Contrainte_temps.svg, Tau_E_centre.svg.
  - déplacement (Ux, Uy, Uz) de cette même tache, par rapport à l'image de référence (comme Uz max).

Cinq figures sont toujours tracées (dont λzz = f(λxx), f(λyy) avec y = 1/x²) : Uz max = f(pression), pression et Uz max = f(temps),
pression = f(E au centre du dôme) (sans l'état plat (0, 0) d'une source corrigée), et « tout en
fonction du temps » : pression, débits volumique et massique du capteur (un axe chacun), E et U au point.

Les taches sont chargées comme pour la déformation (classe Deformation) : exclusions manuelles,
filtre des aberrants et sens de z (dôme vers le haut) y sont appliqués.

Numérotation des images : 0 = état plat (seulement pour une source corrigée), 1..n = photos de
l'essai (la k-ième image de video_extenso_left).

Fichiers :
    <essai>/reconstruction/<source>/      X3d, Y3d, Z3d (entrée)
    <essai>/video_extenso_left/           images de l'essai : temps dans le nom (entrée)
    <essai>/data_ali.txt                  temps, pression du capteur (entrée)
      ou <essai>/gaz.csv                  si data_ali.txt est absent : t_s, keller_bar (pression sous le dôme,
                                          convertie de bar dans unite_pression), flow_mln_min (débit, mL normaux
                                          par min) ; colonnes repérées par leur nom (voir capteur_pression.py)
    <essai>/pression/<source>/            pression_uz.txt (avec Exx, Eyy, Ezz au centre) et figures (sortie)
"""
import glob
import hashlib
import os
import re
import time
import warnings
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

from Pycaso.deformation_class import Deformation
from Pycaso.reconstruction_class import Detect3D
from Pycaso.fichiers import chemin_libre
from Pycaso.capteur_pression import FICHIER_ALI, est_fichier_gaz, fichier_capteur, lire_gaz

FICHIER_CORRECTION = "correction_infos.json"      # présent dans une source corrigée (image 0 = état plat)


def _stats_lignes(v):
    """Moyenne, min et max de chaque ligne (une image par ligne) en ignorant les NaN, sans avertissement."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        return np.nanmean(v, axis=1), np.nanmin(v, axis=1), np.nanmax(v, axis=1)



def numero_image(chemin):
    """Numéro de l'image, lu au début de son nom (000012_4.567.tiff ou 000012.tif -> 12)."""
    try:
        return int(re.match(r"\d+", os.path.basename(chemin)).group())   # 000012_4.567.tiff, 000002.tif
    except (ValueError, AttributeError):
        return 99999


def temps_image(chemin):
    """Temps (s) lu dans le nom de l'image (000012_4.567.tiff -> 4.567) ; NaN s'il n'y en a pas."""
    nom = os.path.basename(chemin)
    if "_" not in nom:
        return float("nan")
    partie = nom.split("_", 1)[1]
    for essai in (partie.split(".t")[0], os.path.splitext(partie)[0]):     # .tif / .tiff, puis autre extension
        try:
            return float(essai)
        except ValueError:
            pass
    return float("nan")


class PressionUz:
    """Courbe pression = f(Uz max) d'un essai."""

    SOUS_DOSSIER_SORTIE = "pression"
    DOSSIER_IMAGES = "video_extenso_left"

    def __init__(self,
                 # --- Essai ---
                 dossier_essai=None,        # ex. ../../Expériences/2026_10_29/essai1 ; None = <aujourd'hui>/essai1
                 source=None,               # reconstruction (Lpform_4, Lpform_4_corrige...) ; None = la première
                 # --- Pression ---
                 fichier_pression="data_ali.txt",   # nom seul : dans le dossier de l'essai ; sinon chemin
                                                    # absolu ou relatif au dossier d'exécution. data_ali.txt
                                                    # absent : gaz.csv du même dossier. Un fichier gaz.csv est
                                                    # lu par nom de colonne (colonnes et séparateur ignorés)
                 colonne_temps=0,
                 colonne_pression=1,
                 colonne_debit_volumique=2, # None (ou colonne absente du fichier) = pas tracé
                 colonne_debit_massique=3,
                 separateur=",",
                 lignes_entete=1,
                 pression_relative=True,    # pression − première mesure du capteur
                 unite_pression="mbar",
                 decalage_temps=0.0,        # (s) temps capteur = temps image + décalage (horloges non synchrones)
                 interpolation="lineaire",  # "lineaire" (entre les 2 mesures qui encadrent) ou "proche"
                 t_debut=None,              # (s, temps capteur) plage gardée : images et mesures hors de
                 t_fin=None,                # [t_debut, t_fin] retirées de tout ; None = pas de limite
                 # --- Uz max ---
                 reference_deplacement=0,   # Uz = z − z(image de référence) ; None = 1re photo de la plage
                                              # de temps ; 0 = état plat si source corrigée
                 centile=100.0,             # 100 = maximum ; 99 ou 99.5 : moins sensible à une tache isolée
                 inverser_z=None,           # None = auto (dôme vers le haut) ; voir Deformation
                 exclusions_manuelles=True, # retirer les taches exclues à la main (retouche_gui)
                 # --- Déformation au centre du dôme (E de Green-Lagrange) ---
                 point_centre=None,         # tache où E est lue (indice de colonne de X3d, voir choisir_point) ;
                                            # None = la tache la plus proche du centre de la zone initiale
                 taille_grille=100,         # grille de la classe Deformation
                 interpolation_deformation="rbf",   # "rbf", "rbf_polynome" ou "griddata" ; voir Deformation
                 rayon_moyenne=8.0,         # (mm, config. initiale) E et ε1, ε2 moyennés sur les nœuds à moins de
                                            # ce rayon du point de mesure ; 0 = nœud seul (très sensible au bruit)
                 # --- Pôle du dôme (élongations et rayons de courbure en chaque point de la zone) ---
                 rayon_pole=10.0,           # (mm, config. initiale) taches autour du point de mesure servant à
                                            # ajuster la surface pour la courbure ; 0 = pas de λ, R, τ
                 epaisseur_initiale=2.0,    # h0 (mm) : contrainte au pôle τ = p R λ / (2 h0) ; None = non calculée
                 loi_courbure=False,        # courbure moyenne κm remplacée, là où elle est incohérente, par la loi
                                            # κm = κ0 + c·p^n ajustée sur toutes les images (voir _loi_courbure)
                 pression_min_courbure=0.0, # (unité de pression) en dessous : κm toujours prise sur la loi
                 # --- Cache des calculs au point de mesure (pression/<source>/cache/point_<tache>.npz) ---
                 cache=True,                # réutiliser E, λ et courbures déjà calculés pour ce point ; recalcul
                                            # automatique si les taches ou un réglage du calcul ont changé
                 cache_essai_complet=True,  # au 1er calcul d'un point : toutes les images de l'essai (plus long
                                            # une fois, puis toute plage de temps est immédiate) ; False = seulement
                                            # les images de la plage, complétées au fil des lancements
                 # --- Résultats ---
                 enregistrer_resultats=True,
                 enregistrer_figures=True,
                 afficher_figures=True,
                 # --- Graphes optionnels (non tracés par défaut) ---
                 graphe_lambda_zz=False,    # λzz = f(λxx), f(λyy) avec y = 1/x² (Lambda_zz.svg)
                 graphe_pole=False,         # pression = f(λ1, λ2) et f(R) autour du point de mesure (Pole.svg)
                 graphe_courbure=False):    # courbure et pression au cours du temps, κm = f(p) (Courbure_temps.svg)
        self.dossier_essai = dossier_essai or Detect3D.chemin_par_defaut(time.strftime("%Y_%m_%d"))
        if source is None:
            dispo = Deformation(dossier_essai=self.dossier_essai, source="-").sources_disponibles()
            source = dispo[0] if dispo else Deformation.SOURCE_DEFAUT
        self.source = source
        self.fichier_pression = fichier_pression
        self.colonne_temps = int(colonne_temps)
        self.colonne_pression = int(colonne_pression)
        self.colonne_debit_volumique = None if colonne_debit_volumique is None else int(colonne_debit_volumique)
        self.colonne_debit_massique = None if colonne_debit_massique is None else int(colonne_debit_massique)
        self.separateur = separateur
        self.lignes_entete = int(lignes_entete)
        self.pression_relative = pression_relative
        self.unite_pression = unite_pression
        self.decalage_temps = float(decalage_temps)
        if interpolation not in ("lineaire", "proche"):
            raise ValueError(f"interpolation : 'lineaire' ou 'proche' (pas {interpolation})")
        self.interpolation = interpolation
        self.t_debut = None if t_debut is None else float(t_debut)
        self.t_fin = None if t_fin is None else float(t_fin)
        if self.t_debut is not None and self.t_fin is not None and self.t_debut >= self.t_fin:
            raise ValueError(f"Plage de temps : début ({self.t_debut:g} s) ≥ fin ({self.t_fin:g} s)")
        self.reference_deplacement = None if reference_deplacement is None else int(reference_deplacement)
        self.centile = float(centile)
        self.inverser_z = inverser_z
        self.exclusions_manuelles = exclusions_manuelles
        if interpolation_deformation not in Deformation.INTERPOLATIONS:
            raise ValueError(f"interpolation_deformation inconnue : {interpolation_deformation} "
                             f"(choix : {', '.join(Deformation.INTERPOLATIONS)})")
        self.point_centre = None if point_centre is None else int(point_centre)
        self.indice_point = None
        self.taille_grille = int(taille_grille)
        self.interpolation_deformation = interpolation_deformation
        self.rayon_moyenne = float(rayon_moyenne)
        if self.rayon_moyenne < 0:
            raise ValueError("rayon_moyenne : rayon ≥ 0 attendu (mm)")
        self.rayon_pole = float(rayon_pole)
        if self.rayon_pole < 0:
            raise ValueError("rayon_pole : rayon ≥ 0 attendu (mm)")
        self.epaisseur_initiale = None if epaisseur_initiale is None else float(epaisseur_initiale)
        if self.epaisseur_initiale is not None and not self.epaisseur_initiale > 0:
            raise ValueError("epaisseur_initiale : épaisseur h0 > 0 attendue (mm)")
        self.loi_courbure = bool(loi_courbure)
        self.pression_min_courbure = float(pression_min_courbure or 0.0)
        self.graphe_courbure = bool(graphe_courbure)
        self.cache = bool(cache)
        self.cache_essai_complet = bool(cache_essai_complet)
        self.enregistrer_resultats = enregistrer_resultats
        self.enregistrer_figures = enregistrer_figures
        self.afficher_figures = afficher_figures
        self.graphe_lambda_zz = bool(graphe_lambda_zz)
        self.graphe_pole = bool(graphe_pole)

    RESULTATS = ("resultats", "deformation", "capteur")

    def parametres(self):
        """Paramètres sous forme de dictionnaire (pour affichage)."""
        return {k: v for k, v in vars(self).items() if k not in self.RESULTATS}

    # ----- chemins -----

    @property
    def dossier_source(self):
        return Path(self.dossier_essai) / Detect3D.SOUS_DOSSIER_SORTIE / self.source

    @property
    def dossier_sortie(self):
        """<essai>/pression/<source>."""
        return Path(self.dossier_essai) / self.SOUS_DOSSIER_SORTIE / self.source

    @property
    def chemin_pression(self):
        """Nom seul (data_ali.txt) : dans le dossier de l'essai ; sinon le chemin tel quel.

        Si data_ali.txt n'existe pas, le gaz.csv du même dossier est pris à sa place.
        """
        p = Path(self.fichier_pression)
        p = p if p.is_absolute() or p.parent != Path(".") else Path(self.dossier_essai) / p
        if p.name == FICHIER_ALI and not p.is_file():
            autre = fichier_capteur(p.parent)
            if autre is not None:
                return autre
        return p

    @property
    def format_gaz(self):
        """Vrai si le fichier du capteur est au format gaz.csv (keller_bar, t_s, flow_mln_min)."""
        return est_fichier_gaz(self.chemin_pression)

    @property
    def est_corrigee(self):
        return (self.dossier_source / FICHIER_CORRECTION).is_file()

    def images_essai(self):
        """Images de l'essai (video_extenso_left), triées par numéro ; les masques et photo_init sont ignorés."""
        d = Path(self.dossier_essai) / self.DOSSIER_IMAGES
        return sorted(glob.glob(str(d / "[0-9]*")), key=numero_image)

    def lire_pression(self):
        """(temps, pression) du capteur, triés par temps ; pression relative à la 1re mesure si demandé."""
        if self.format_gaz:
            g = lire_gaz(self.chemin_pression, self.unite_pression)
            t, p = g["t"], g["pression"]
        else:
            donnees = np.loadtxt(self.chemin_pression, delimiter=self.separateur or None,
                                 skiprows=self.lignes_entete, ndmin=2)
            t, p = donnees[:, self.colonne_temps], donnees[:, self.colonne_pression]
        if self.pression_relative:
            p = p - p[0]                                 # 1re mesure dans l'ordre du fichier, comme getuzpress
        ordre = np.argsort(t)
        return t[ordre], p[ordre]

    def lire_capteur(self):
        """Toutes les mesures du capteur, triées par temps (même lecture que lire_pression).

        Renvoie un dict : "t", "pression" (relative si demandé), et, si leur colonne existe,
        "debit_volumique", "debit_massique" ; "noms" : nom de chaque grandeur lu dans l'en-tête.
        gaz.csv : pas de débit volumique ; flow_mln_min (mL normaux / min) est le débit massique.
        """
        if self.format_gaz:
            g = lire_gaz(self.chemin_pression, self.unite_pression)
            t, p = g["t"], g["pression"]
            if self.pression_relative:
                p = p - p[0]
            ordre = np.argsort(t)
            res = {"t": t[ordre], "pression": p[ordre], "noms": {"pression": g["noms"]["pression"]}}
            if "debit" in g:
                res["debit_massique"] = g["debit"][ordre]
                res["noms"]["debit_massique"] = g["noms"]["debit"]
            return res
        donnees = np.loadtxt(self.chemin_pression, delimiter=self.separateur or None, skiprows=self.lignes_entete,
                             ndmin=2)
        entete = []
        if self.lignes_entete >= 1:
            with open(self.chemin_pression, encoding="utf-8", errors="replace") as fh:
                for _ in range(self.lignes_entete):
                    ligne = fh.readline()
                entete = [c.strip() for c in ligne.strip().split(self.separateur or None)]
        t = donnees[:, self.colonne_temps]
        p = donnees[:, self.colonne_pression]
        if self.pression_relative:
            p = p - p[0]
        ordre = np.argsort(t)
        res = {"t": t[ordre], "pression": p[ordre], "noms": {}}
        for cle, col in (("pression", self.colonne_pression),
                         ("debit_volumique", self.colonne_debit_volumique),
                         ("debit_massique", self.colonne_debit_massique)):
            if col is None or not 0 <= col < donnees.shape[1]:
                continue
            if cle != "pression":
                res[cle] = donnees[ordre, col]
            if col < len(entete) and entete[col]:
                res["noms"][cle] = entete[col]
        return res

    @staticmethod
    def ligne(numero, nb_lignes, corrigee):
        """Numéro d'image (0 = état plat, 1..n = photos, -1 = dernière) -> ligne de X3d.

        Sans état plat (source non corrigée), l'image 0 n'existe pas : la 1re photo est prise à la place.
        """
        if numero < 0:
            return range(nb_lignes)[numero]
        if not corrigee:
            numero = max(numero - 1, 0)
        return range(nb_lignes)[numero]

    def pression_aux_temps(self, t, t_p, p_p):
        """Pression aux temps t (NaN hors de la plage du capteur) : interpolation linéaire ou mesure la plus proche."""
        if self.interpolation == "lineaire":
            return np.interp(t, t_p, p_p, left=np.nan, right=np.nan)
        res = np.full(len(t), np.nan)
        ok = np.isfinite(t) & (t >= t_p[0]) & (t <= t_p[-1])
        i = np.clip(np.searchsorted(t_p, t[ok]), 1, len(t_p) - 1)
        plus_proche = np.where(np.abs(t_p[i - 1] - t[ok]) <= np.abs(t_p[i] - t[ok]), i - 1, i)
        res[ok] = p_p[plus_proche]
        return res

    def dans_plage(self, t_capteur):
        """Masque des temps (temps capteur) dans [t_debut, t_fin] ; NaN -> False."""
        t = np.asarray(t_capteur, dtype=float)
        ok = np.isfinite(t)
        if self.t_debut is not None:
            ok &= t >= self.t_debut
        if self.t_fin is not None:
            ok &= t <= self.t_fin
        return ok

    @property
    def plage_limitee(self):
        return self.t_debut is not None or self.t_fin is not None

    def texte_plage(self):
        a = "début" if self.t_debut is None else f"{self.t_debut:g} s"
        b = "fin" if self.t_fin is None else f"{self.t_fin:g} s"
        return f"{a} → {b}"

    @staticmethod
    def ecart_mesure(t, t_p):
        """Écart (s) entre chaque temps t et la mesure du capteur la plus proche."""
        res = np.full(len(t), np.nan)
        ok = np.isfinite(t)
        i = np.clip(np.searchsorted(t_p, t[ok]), 1, len(t_p) - 1)
        res[ok] = np.minimum(np.abs(t_p[i - 1] - t[ok]), np.abs(t_p[i] - t[ok]))
        return res

    def pression_lignes(self, nb_lignes):
        """Temps et pression de chaque ligne de la reconstruction (une ligne = une image de X3d).

        Renvoie un dict : numeros (numéro d'image : 0 = état plat si source corrigée, sinon 1 = 1re photo),
        temps, pression (NaN hors de la plage du capteur), ecart (s, à la mesure la plus proche),
        t_p (temps du capteur), nb_photos, hors (images hors de la plage du capteur).
        """
        corrigee = self.est_corrigee
        decalage = 0 if corrigee else 1                   # numéro d'image = ligne (+1 sans état plat)
        images = self.images_essai()
        nb_photos = nb_lignes - (1 if corrigee else 0)
        if len(images) < nb_photos:
            raise ValueError(f"{len(images)} image(s) dans {Path(self.dossier_essai) / self.DOSSIER_IMAGES}, "
                             f"mais {nb_photos} dans la reconstruction")
        temps_photos = np.array([temps_image(f) for f in images[:nb_photos]])
        if np.isnan(temps_photos).all():
            raise ValueError("Aucun temps lu dans les noms des images (format attendu : 000012_4.567.tiff)")
        temps = np.concatenate(([np.nan], temps_photos)) if corrigee else temps_photos
        t_p, p_p = self.lire_pression()
        pression = self.pression_aux_temps(temps + self.decalage_temps, t_p, p_p)
        hors = np.isfinite(temps) & ~np.isfinite(pression)
        ecart = self.ecart_mesure(temps + self.decalage_temps, t_p)
        if corrigee:
            pression[0] = 0.0 if self.pression_relative else np.nan      # état plat : avant la mise en pression
        return {"numeros": np.arange(nb_lignes) + decalage, "temps": temps, "pression": pression,
                "ecart": ecart, "t_p": t_p, "nb_photos": nb_photos, "temps_photos": temps_photos, "hors": hors}

    # ----- point de mesure -----

    EXTENSIONS_IMAGES = (".tif", ".tiff", ".svg", ".jpg", ".jpeg", ".bmp")
    DOSSIERS_PHOTOS = {"L": "video_extenso_left", "R": "video_extenso_right"}

    def _deformation(self):
        """Deformation réglée comme ce calcul (chargement des taches, grille, interpolation)."""
        return Deformation(dossier_essai=self.dossier_essai, source=self.source,
                           inverser_z=self.inverser_z, 
                           exclusions_manuelles=self.exclusions_manuelles,
                           taille_grille=self.taille_grille,
                           interpolation=self.interpolation_deformation)

    @property
    def fichier_Lp(self):
        """Lp_final.npy (positions en pixels des taches), ou Lp_final_corrige.npy pour une source corrigée."""
        nom = Detect3D.FICHIER_LP_CORRIGE if self.est_corrigee else Detect3D.FICHIER_LP
        return Path(self.dossier_essai) / Detect3D.SOUS_DOSSIER_ENTREE / nom

    def pixels_taches(self, nb_colonnes):
        """Positions en pixels (x, y) des taches de l'image 0 : [gauche, droite], chacune (nb_colonnes, 2).

        Les colonnes sont celles de X3d : un indice de tache désigne le même point matériel partout.
        Image 0 = état plat (photo_init) pour une source corrigée, sinon la 1re photo de l'essai.
        """
        Lp = np.load(self.fichier_Lp, allow_pickle=True)
        ligne = 0
        res = []
        for cote in (0, 1):
            p = np.asarray(Lp[ligne][cote], dtype=float)
            if p.ndim == 2 and p.shape[0] != nb_colonnes and p.shape[1] == nb_colonnes:
                p = p.T                                    # stocké (2, taches)
            if p.ndim != 2 or p.shape[0] != nb_colonnes or p.shape[1] < 2:
                raise ValueError(f"{self.fichier_Lp.name} : {p.shape} ne correspond pas aux "
                                 f"{nb_colonnes} taches de X3d")
            res.append(p[:, :2])
        return res

    def chemin_photo_init(self, cote):
        """photo_init de la caméra "L" ou "R" (dans video_extenso_left / _right, sinon dans l'essai) ; None si absente."""
        for d in (Path(self.dossier_essai) / self.DOSSIERS_PHOTOS[cote], Path(self.dossier_essai)):
            trouves = sorted(p for p in d.glob("photo_init*")
                             if p.is_file() and p.suffix.lower() in self.EXTENSIONS_IMAGES)
            propres = [p for p in trouves if p.stem.lower().endswith(cote.lower())]
            if propres or (trouves and d.name == self.DOSSIERS_PHOTOS[cote]):
                return (propres or trouves)[0]
        return None

    @staticmethod
    def indice_centre(d):
        """Tache (colonne de X3d) la plus proche du centre de la zone initiale (image 0) ; d : Deformation chargée."""
        x0, y0 = d.X[0], d.Y[0]
        ok = np.isfinite(x0) & np.isfinite(y0) & np.isfinite(d.Z[0])
        if not ok.any():
            raise ValueError("Aucune tache valide à l'image 0")
        xc, yc = (x0[ok].min() + x0[ok].max()) / 2, (y0[ok].min() + y0[ok].max()) / 2
        dist = np.hypot(x0 - xc, y0 - yc)
        dist[~ok] = np.inf
        return int(np.argmin(dist))

    def deformation_centre(self, d, lignes=None):
        """Exx, Eyy, Ezz (Green-Lagrange, / image 0) de chaque image au point de mesure.

        Le point est la tache point_centre (colonne de X3d), ou la plus proche du centre de la zone initiale
        si point_centre est None. E est lu au nœud de la grille le plus proche de sa position initiale.
        d : Deformation dont les taches sont déjà chargées (charger). Seul ce point est conservé pour chaque
        image, pour ne pas garder tous les champs en mémoire. lignes : lignes de X3d calculées (None = toutes,
        les autres restent NaN).
        Renvoie ((x, y) du nœud, tableau (images, 3)) ; l'indice de la tache est dans self.indice_point.
        """
        j = self.indice_centre(d) if self.point_centre is None else self.point_centre
        if not 0 <= j < d.X.shape[1]:
            raise ValueError(f"Tache {j} inexistante ({d.X.shape[1]} taches : 0 à {d.X.shape[1] - 1})")
        if not (np.isfinite(d.X[0, j]) and np.isfinite(d.Y[0, j]) and np.isfinite(d.Z[0, j])):
            raise ValueError(f"Tache {j} absente, exclue ou aberrante à l'image 0 : en choisir une autre")
        self.indice_point = j
        d.grille = d.construire_grille()
        d._r_ref = (None, None)
        g = d.grille
        dist = (g["X"] - d.X[0, j]) ** 2 + (g["Y"] - d.Y[0, j]) ** 2
        dist[~g["dedans"]] = np.inf                        # nœud hors du masque : NaN
        ic, jc = np.unravel_index(np.argmin(dist), dist.shape)
        centre = (float(g["X"][ic, jc]), float(g["Y"][ic, jc]))
        # zone de moyenne : la dérivée en un seul nœud amplifie le bruit des taches (≈ bruit / pas des taches,
        # soit ~1 % de déformation pour 0,02 mm de bruit) ; on moyenne C sur un petit disque autour du point
        zone = g["dedans"] & (np.hypot(g["X"] - d.X[0, j], g["Y"] - d.Y[0, j]) <= self.rayon_moyenne)
        zone[ic, jc] = True
        print(f"E au point de mesure : moyenne sur {int(zone.sum())} nœud(s) à moins de {self.rayon_moyenne:g} mm")
        nb = len(d.X)
        E = np.full((nb, 3), np.nan)
        self.eps_principales = np.full((nb, 2), np.nan)     # ε1 = λ1 − 1 ≥ ε2 = λ2 − 1 (dans le plan tangent)
        lignes = range(nb) if lignes is None else list(lignes)
        pole = self._preparer_pole(d, j, ic, jc, nb) if self.rayon_pole > 0 else None

        # cache : lignes déjà calculées pour ce point avec les mêmes taches et les mêmes réglages
        fait = np.zeros(nb, dtype=bool)
        cle = None
        if self.cache:
            cle = self._cle_cache(d, j)
            fait = self._lire_cache(j, cle, E, pole)
            if self.cache_essai_complet:
                lignes = range(nb)
        a_faire = [k for k in lignes if not fait[k]]
        if self.cache and fait.any():
            print(f"Cache du point {j} : {int(fait.sum())} image(s) déjà calculée(s), {len(a_faire)} à calculer")
        try:
            for i, k in enumerate(a_faire):
                print(f"Déformation au point {j} : image {i + 1} / {len(a_faire)}", end="\r")
                ch = d.calculer(k)
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", RuntimeWarning)
                    Cm = np.nanmean(ch["C"][zone], axis=0)
                E[k] = np.diag(0.5 * (Cm - np.eye(3)))
                if np.isfinite(Cm[:2, :2]).all():
                    lam = np.sqrt(np.linalg.eigvalsh(Cm[:2, :2]))
                    self.eps_principales[k] = lam[1] - 1, lam[0] - 1
                if pole is not None:
                    self._calculer_pole(d, ch, k, pole)
                fait[k] = True
                if self.cache and (i + 1) % self.CACHE_TOUS_LES == 0:
                    self._ecrire_cache(j, cle, fait, E, pole)      # sauvegarde régulière : un arrêt ne perd rien
        finally:
            if self.cache and a_faire:
                self._ecrire_cache(j, cle, fait, E, pole)
        if a_faire:
            print()
        self.pole = pole
        return centre, E

    # ----- cache des calculs au point de mesure -----

    VERSION_CACHE = 1                  # à incrémenter si le calcul au point change (invalide les anciens caches)
    CACHE_TOUS_LES = 100               # images calculées entre deux sauvegardes du cache
    CLES_CACHE_POLE = ("lambda_1", "lambda_2", "kappa_1", "kappa_2", "ecart_rms")

    def chemin_cache(self, j):
        return self.dossier_sortie / "cache" / f"point_{j}.npz"

    def _cle_cache(self, d, j):
        """Empreinte de tout ce dont dépend le calcul au point : taches chargées (après exclusions et inversion
        de z) et réglages (point, grille, interpolation, rayons). Indépendante de la pression et de la plage de
        temps, qui ne servent qu'après."""
        h = hashlib.sha1()
        for a in (d.X, d.Y, d.Z):
            h.update(np.ascontiguousarray(a, dtype=np.float64).tobytes())
        reglages = (self.VERSION_CACHE, int(j), d.X.shape, d.taille_grille, d.interpolation, d.fonction_rbf,
                    d.lissage, self.rayon_moyenne, self.rayon_pole, self.DEGRE_POLE, self.MIN_TACHES_COURBURE)
        h.update(repr(reglages).encode())
        return h.hexdigest()

    def _lire_cache(self, j, cle, E, pole):
        """Remplit E, eps_principales et les tableaux du pôle avec le cache du point j s'il est à jour.
        Renvoie le masque des lignes déjà calculées (tout False si pas de cache valable)."""
        nb = len(E)
        fait = np.zeros(nb, dtype=bool)
        chemin = self.chemin_cache(j)
        if not chemin.is_file():
            return fait
        try:
            with np.load(chemin, allow_pickle=False) as c:
                if str(c["cle"]) != cle or c["fait"].shape != (nb,):
                    print(f"Cache du point {j} périmé (taches ou réglages modifiés) : recalcul")
                    return fait
                if pole is not None and any(k not in c or c[k].shape != pole[k].shape for k in self.CLES_CACHE_POLE):
                    print(f"Cache du point {j} sans la zone du pôle demandée : recalcul")
                    return fait
                fait = c["fait"].astype(bool)
                E[fait] = c["E"][fait]
                self.eps_principales[fait] = c["eps"][fait]
                if pole is not None:
                    for k in self.CLES_CACHE_POLE:
                        pole[k][fait] = c[k][fait]
        except Exception as e:                              # fichier tronqué ou illisible : on repart de zéro
            print(f"Cache du point {j} illisible ({e}) : recalcul")
            return np.zeros(nb, dtype=bool)
        return fait

    def _ecrire_cache(self, j, cle, fait, E, pole):
        chemin = self.chemin_cache(j)
        chemin.parent.mkdir(parents=True, exist_ok=True)
        donnees = {"cle": np.array(cle), "fait": fait, "E": E, "eps": self.eps_principales}
        if pole is not None:
            donnees.update({k: pole[k] for k in self.CLES_CACHE_POLE})
        tmp = chemin.with_name(chemin.stem + "_tmp.npz")
        np.savez(tmp, **donnees)
        os.replace(tmp, chemin)                             # remplacement atomique : jamais de cache à moitié écrit

    # ----- pôle du dôme -----

    DEGRE_POLE = 2                     # degré du polynôme z(u, v) ajusté sur les taches de la zone du pôle :
                                       # 2 = paraboloïde osculateur, le plus robuste au bruit sur une petite zone
    MIN_TACHES_COURBURE = 25           # moins de taches dans la zone : les plus proches de l'axe sont prises
    UNITES_PRESSION = {"Pa": 1.0, "hPa": 100.0, "kPa": 1e3, "MPa": 1e6, "mbar": 100.0, "bar": 1e5,
                       "psi": 6894.757, "mmHg": 133.322}

    def _preparer_pole(self, d, j, ic, jc, nb):
        """Nœuds de la grille et taches dans le disque de rayon rayon_pole autour de la tache j (image 0)."""
        g = d.grille
        dist = np.hypot(g["X"] - d.X[0, j], g["Y"] - d.Y[0, j])
        noeuds = g["dedans"] & (dist <= self.rayon_pole)
        noeuds[ic, jc] = True                              # au moins le nœud du point de mesure
        valides = np.isfinite(d.X[0]) & np.isfinite(d.Y[0]) & np.isfinite(d.Z[0])
        dist_t = np.where(valides, np.hypot(d.X[0] - d.X[0, j], d.Y[0] - d.Y[0, j]), np.inf)
        taches = dist_t <= self.rayon_pole
        n = int(noeuds.sum())
        print(f"Courbure au point de mesure : surface ajustée sur les taches à moins de {self.rayon_pole:g} mm "
              f"de la tache {j} ({int(taches.sum())} taches)")
        if taches.sum() < self.MIN_TACHES_COURBURE:          # courbure = dérivée seconde : il faut assez de taches
            k = min(self.MIN_TACHES_COURBURE, int(valides.sum()))
            taches = dist_t <= np.sort(dist_t)[k - 1]
            print(f"   courbure : trop peu de taches dans la zone, ajustement sur les {int(taches.sum())} taches "
                  f"les plus proches (jusqu'à {np.sort(dist_t)[k - 1]:.3g} mm de l'axe)")
        vide = lambda: np.full((nb, n), np.nan)
        i_point = int(np.searchsorted(np.flatnonzero(noeuds.ravel()), np.ravel_multi_index((ic, jc), noeuds.shape)))
        return {"i_point": i_point, "noeuds": noeuds, "taches": taches, "X0": g["X"][noeuds], "Y0": g["Y"][noeuds],
                "rho0": dist[noeuds], "lambda_1": vide(), "lambda_2": vide(), "kappa_1": vide(), "kappa_2": vide(),
                "ecart_rms": np.full(nb, np.nan)}

    def _calculer_pole(self, d, ch, k, pole):
        """Image k : élongations principales dans le plan et courbures principales en chaque nœud de la zone.

        Élongations : valeurs propres de la métrique C restreinte au plan tangent (F1ᵀF1), λ1 ≥ λ2.
        Courbures : polynôme z(u, v) de degré DEGRE_POLE ajusté sur les taches
        de la zone, dans un repère local (plan moyen des taches, normale vers le haut), dérivé
        analytiquement en chaque nœud ; κ1 ≥ κ2 > 0 pour un dôme gonflé (1/mm).
        """
        m = pole["noeuds"]
        C2 = ch["C"][m][:, :2, :2]
        ok = np.isfinite(C2).all(axis=(1, 2))
        l2 = np.full((len(C2), 2), np.nan)
        if ok.any():
            l2[ok] = np.linalg.eigvalsh(C2[ok])
        with np.errstate(invalid="ignore"):
            pole["lambda_1"][k], pole["lambda_2"][k] = np.sqrt(l2[:, 1]), np.sqrt(l2[:, 0])

        P = np.column_stack((d.X[k], d.Y[k], d.Z[k]))[pole["taches"]]
        P = P[np.isfinite(P).all(axis=1)]
        if len(P) < 6:
            return
        deg = self.DEGRE_POLE
        P0 = P.mean(axis=0)
        _, _, Vt = np.linalg.svd(P - P0)
        if Vt[2, 2] < 0:
            Vt = -Vt
        u, v, w = ((P - P0) @ Vt.T).T                       # repère local : (u, v) dans le plan moyen, w normal
        s = max(np.max(np.hypot(u, v)), 1e-9)
        exps = [(a, b) for a in range(deg + 1) for b in range(deg + 1 - a)]
        A = np.column_stack([(u / s) ** a * (v / s) ** b for a, b in exps])
        coef, *_ = np.linalg.lstsq(A, w, rcond=None)
        pole["ecart_rms"][k] = float(np.sqrt(np.mean((A @ coef - w) ** 2)))

        r = ch["U"][m] + d._r_ref[1][m]                     # positions actuelles des nœuds (U = r − r(image 0))
        q = (r - P0) @ Vt.T
        uu, vv = q[:, 0] / s, q[:, 1] / s

        def derivee(du, dv):
            tot = np.zeros_like(uu)
            for c, (a, b) in zip(coef, exps):
                if a >= du and b >= dv:
                    fa = np.prod(range(a - du + 1, a + 1)) if du else 1
                    fb = np.prod(range(b - dv + 1, b + 1)) if dv else 1
                    tot += c * fa * fb * uu ** (a - du) * vv ** (b - dv)
            return tot / s ** (du + dv)

        p, qq = derivee(1, 0), derivee(0, 1)
        r_, s_, t_ = derivee(2, 0), derivee(1, 1), derivee(0, 2)
        g1 = 1 + p ** 2 + qq ** 2
        H = -((1 + qq ** 2) * r_ - 2 * p * qq * s_ + (1 + p ** 2) * t_) / (2 * g1 ** 1.5)   # > 0 : dôme
        K = (r_ * t_ - s_ ** 2) / g1 ** 2
        ecart = np.sqrt(np.clip(H ** 2 - K, 0, None))
        pole["kappa_1"][k], pole["kappa_2"][k] = H + ecart, H - ecart

    # ----- point d'entrée -----

    def lancer(self):
        """Calcule Uz max et la pression de chaque image ; enregistre le tableau et les figures.

        Renvoie un dict : image, temps, pression, uz_max (tableaux, une valeur par image de l'essai).
        """
        if not self.chemin_pression.is_file():
            raise FileNotFoundError(f"Fichier de pression introuvable : {self.chemin_pression}")
        self.deformation = d = self._deformation()
        if not d._complet(d.dossier_entree):
            raise FileNotFoundError(f"X3d.txt, Y3d.txt, Z3d.txt introuvables dans {d.dossier_entree}")
        X, Y, Z = d.charger()
        nb_lignes = len(Z)
        corrigee = self.est_corrigee

        # temps des images : la ligne k de la reconstruction est la (k + 1 − décalage)-ième photo de l'essai
        lp = self.pression_lignes(nb_lignes)
        numeros, temps, pression, ecart, hors = lp["numeros"], lp["temps"], lp["pression"], lp["ecart"], lp["hors"]
        t_p, nb_photos, temps_photos = lp["t_p"], lp["nb_photos"], lp["temps_photos"]

        # plage de temps choisie : images gardées (l'état plat, référence de E, est toujours gardé)
        garde = self.dans_plage(temps + self.decalage_temps)
        if corrigee:
            garde[0] = True
        if not garde[1 if corrigee else 0:].any():
            raise ValueError(f"Aucune photo dans la plage de temps {self.texte_plage()} (temps capteur)")
        if self.plage_limitee:
            print(f"Plage de temps {self.texte_plage()} (temps capteur) : {int(garde.sum()) - int(corrigee)} "
                  f"photo(s) gardée(s) sur {nb_photos}")

        # référence des déplacements : 1re photo de la plage (None) ou l'image demandée
        if self.reference_deplacement is None:
            ref = int(np.flatnonzero(garde & np.isfinite(temps))[0])
        else:
            ref = self.ligne(self.reference_deplacement, nb_lignes, corrigee)
        Uz = Z - Z[ref]
        with np.errstate(all="ignore"):
            uz_max = np.array([np.nanpercentile(u, self.centile) if np.isfinite(u).any() else np.nan for u in Uz])
        print(f"{nb_photos} photos de l'essai, temps {np.nanmin(temps_photos):.3g} à {np.nanmax(temps_photos):.3g} s ; "
              f"capteur : {len(t_p)} mesures, {t_p.min():.3g} à {t_p.max():.3g} s"
              + (f" ; ⚠ {hors.sum()} image(s) hors de la plage du capteur (pression NaN)" if hors.any() else ""))
        print(f"Pression {'interpolée linéairement' if self.interpolation == 'lineaire' else 'de la mesure la plus proche'}"
              + (f", décalage {self.decalage_temps:+g} s" if self.decalage_temps else "")
              + (f" ; mesure la plus proche à {np.nanmax(ecart):.3g} s au plus d'une image" if np.isfinite(ecart).any() else ""))
        print(f"Uz = z − z(image {numeros[ref]}){' (z inversé)' if d.z_inverse else ''} ; "
              f"Uz max {'= maximum' if self.centile >= 100 else f'= centile {self.centile:g}'} : "
              f"de {np.nanmin(uz_max):.3g} à {np.nanmax(uz_max):.3g} mm")

        self.centre, E = self.deformation_centre(d, np.flatnonzero(garde))
        print(f"E à la tache {self.indice_point}{' (automatique)' if self.point_centre is None else ''}, "
              f"nœud de grille x = {self.centre[0]:.4g} mm, y = {self.centre[1]:.4g} mm ; "
              f"Exx de {np.nanmin(E[:, 0]):.3g} à {np.nanmax(E[:, 0]):.3g}")

        j = self.indice_point                             # déplacement de la tache de mesure / image de référence
        U = np.column_stack((X[:, j] - X[ref, j], Y[:, j] - Y[ref, j], Z[:, j] - Z[ref, j]))
        print(f"U à la tache {j} / image {numeros[ref]} : Uz de {np.nanmin(U[:, 2]):.3g} à {np.nanmax(U[:, 2]):.3g} mm")
        self.ref_deplacement = int(numeros[ref])
        c = self.lire_capteur()
        dedans = self.dans_plage(c["t"])
        self.capteur = {k: (v[dedans] if isinstance(v, np.ndarray) else v) for k, v in c.items()}

        tout = {"image": numeros, "temps": temps, "pression": pression, "uz_max": uz_max,
                "ecart_mesure": ecart, "Exx": E[:, 0], "Eyy": E[:, 1], "Ezz": E[:, 2],
                "eps1": self.eps_principales[:, 0], "eps2": self.eps_principales[:, 1],
                "lambda1": 1 + self.eps_principales[:, 0], "lambda2": 1 + self.eps_principales[:, 1],
                "lambda_eq": np.sqrt((1 + self.eps_principales[:, 0]) * (1 + self.eps_principales[:, 1])),
                "Ux": U[:, 0], "Uy": U[:, 1], "Uz": U[:, 2]}
        self.resultats = {k: v[garde] for k, v in tout.items()}      # seulement les images de la plage
        numeros, temps, pression, uz_max = (self.resultats[k] for k in ("image", "temps", "pression", "uz_max"))
        E, U = E[garde], U[garde]
        if self.enregistrer_resultats or self.enregistrer_figures:
            self.dossier_sortie.mkdir(parents=True, exist_ok=True)
        if self.enregistrer_resultats:
            fichier = chemin_libre(self.dossier_sortie / "pression_uz.txt")
            np.savetxt(fichier,
                       np.column_stack((numeros, temps, pression, uz_max, E, U)),
                       fmt=["%d"] + ["%.6g"] * 9,
                       header=f"image temps_s pression_{self.unite_pression} uz_max_mm "
                              f"Exx Eyy Ezz Ux_mm Uy_mm Uz_mm (tache {self.indice_point} : x={self.centre[0]:.4g} "
                              f"y={self.centre[1]:.4g} mm ; U / image {self.ref_deplacement}"
                              + (f" ; plage {self.texte_plage()} (temps capteur)" if self.plage_limitee else "")
                              + ")")
            print(f"Tableau enregistré : {fichier}")
        self._finir_pole(garde)
        if self.enregistrer_figures or self.afficher_figures:
            self.tracer()
        return self.resultats

    def valeur_point(self, cle):
        """Grandeur du pôle (λ1, λ2, λeq, R, τ...) au nœud du point de mesure, une valeur par image."""
        pole = getattr(self, "pole", None)
        if pole is None or cle not in pole:
            return None
        return pole[cle][:, pole["i_point"]]

    def _finir_pole(self, garde):
        """Zone du pôle : garde les images de la plage, enregistre pole.txt (une ligne par image et par nœud)."""
        pole = getattr(self, "pole", None)
        if pole is None:
            return
        for cle in ("lambda_1", "lambda_2", "kappa_1", "kappa_2", "ecart_rms"):
            pole[cle] = pole[cle][garde]
        r = self.resultats
        km = (pole["kappa_1"] + pole["kappa_2"]) / 2                           # 1/mm, > 0 pour un dôme
        pole["kappa_m_brut"] = km.copy()
        pole["incoherent"] = np.zeros(km.shape, dtype=bool)
        pole["loi"] = None
        if self.loi_courbure:
            plat = np.zeros(len(km), dtype=bool)
            if self.est_corrigee:
                plat[0] = True                                  # état plat : courbure nulle, hors de la loi
            km, pole["incoherent"], pole["loi"] = self._loi_courbure(r["pression"], km, plat)
        pole["kappa_m"] = km
        with np.errstate(invalid="ignore", divide="ignore"):
            if self.loi_courbure:                               # κm ≤ 0 : pas de dôme, pas de rayon
                pole["R_moyen"] = np.where(km > 0, 1 / km, np.nan)
            else:
                pole["R_moyen"] = 1 / np.abs(km)                                # mm, rayon de la courbure moyenne
            lam = np.sqrt(pole["lambda_1"] * pole["lambda_2"])
        pole["lambda_eq"] = lam
        nb_i, nb_n = pole["lambda_1"].shape
        if self.epaisseur_initiale is not None:
            if self.unite_pression not in self.UNITES_PRESSION:
                print(f"⚠ unité de pression {self.unite_pression!r} inconnue ({', '.join(self.UNITES_PRESSION)}) : "
                      "contrainte non calculée")
            else:
                if not self.pression_relative:
                    print("⚠ pression non relative : la contrainte demande la surpression (cocher « pression relative »)")
                p_pa = r["pression"][:, None] * self.UNITES_PRESSION[self.unite_pression]
                h0 = self.epaisseur_initiale
                # MPa : Pa · mm / mm = Pa, / 1e6
                with np.errstate(invalid="ignore"):          # p = 0 et R = ∞ (état plat) : NaN
                    pole["tau"] = p_pa * pole["R_moyen"] * lam / (2 * h0) / 1e6
                    pole["sigma_cauchy"] = p_pa * pole["R_moyen"] * lam ** 2 / (2 * h0) / 1e6
        if self.enregistrer_resultats:
            pt = lambda cle: pole[cle][:, pole["i_point"]] if cle in pole else np.full(nb_i, np.nan)
            tab = np.column_stack((r["image"], r["temps"], r["pression"], pt("lambda_1"), pt("lambda_2"),
                                   pt("lambda_eq"), pt("kappa_1") * 1e3, pt("kappa_2") * 1e3, pt("R_moyen"),
                                   pt("tau"), pt("sigma_cauchy"), pt("kappa_m_brut") * 1e3, pt("kappa_m") * 1e3,
                                   pt("incoherent").astype(int)))
            fichier = chemin_libre(self.dossier_sortie / "pole.txt")
            np.savetxt(fichier, tab, fmt=["%d"] + ["%.6g"] * 12 + ["%d"],
                       header=f"au point de mesure (tache {self.indice_point}, x = {self.centre[0]:.4g} mm, "
                              f"y = {self.centre[1]:.4g} mm) ; courbure : surface ajustée sur les taches à moins de "
                              f"{self.rayon_pole:g} mm (au moins {self.MIN_TACHES_COURBURE})\n"
                              f"image temps_s pression_{self.unite_pression} lambda_1 lambda_2 lambda_eq=sqrt(l1.l2) "
                              "kappa_1_1/m kappa_2_1/m R_moyen_mm=2/(k1+k2) "
                              f"tau_MPa=pR.lambda_eq/(2h0) sigma_MPa=pR.lambda_eq^2/(2h0) (h0 = "
                              f"{self.epaisseur_initiale} mm) kappa_m_brut_1/m kappa_m_retenue_1/m "
                              "incoherent(1=remplacée par la loi)")
            print(f"Point de mesure : élongations, courbure et contrainte enregistrées dans {fichier}")

    EXPOSANTS_LOI = np.linspace(0.15, 1.5, 28)   # exposants n essayés pour κm = κ0 + c·p^n
    SEUIL_LOI = 3.0                               # écart à la loi au-delà duquel κm est incohérente (en écarts-types
                                                  # robustes : 1,4826 × écart absolu médian)

    def _loi_courbure(self, pression, km, plat):
        """Remplace les courbures moyennes incohérentes par une loi κm = κ0 + c·p^n ajustée en chaque nœud.

        La courbure du dôme dépend de la pression, pas du temps : la loi est donc ajustée en fonction de p (elle
        vaut aussi à la décharge, à l'hystérésis près). κ0 = courbure au repos (membrane déjà bombée), n ≈ 1/3
        pour une membrane initialement plane (solution de Hencky). Pour chaque exposant n essayé, κ0 et c (> 0)
        sont obtenus par moindres carrés ; on garde le n qui ajuste le mieux. Les points écartés de plus de
        SEUIL_LOI écarts-types robustes sont retirés et l'ajustement est refait, jusqu'à stabilité.

        Incohérentes (remplacées par la loi) : κm ≤ 0 (pas de dôme), p < pression_min_courbure, points écartés,
        et images où la surface n'a pas pu être ajustée. pression : (images,) ; km : (images, nœuds) ; plat :
        (images,) état plat exclu. Renvoie (km corrigée, masque incohérent, loi au point de mesure ou None).
        """
        p = np.clip(np.asarray(pression, dtype=float), 0, None)
        P = np.broadcast_to(p[:, None], km.shape)
        avec_p = np.isfinite(P) & ~plat[:, None]
        mesure = avec_p & np.isfinite(km)
        garde = mesure & (P >= self.pression_min_courbure) & (km > 0)
        nb_n = km.shape[1]
        meilleur = {"n": np.full(nb_n, np.nan), "k0": np.full(nb_n, np.nan), "c": np.full(nb_n, np.nan)}
        for _ in range(10):
            sse_min = np.full(nb_n, np.inf)
            w = garde.astype(float)
            y = np.where(garde, km, 0.0)
            S0 = w.sum(0)
            for n in self.EXPOSANTS_LOI:
                x = np.where(garde, P ** n, 0.0)
                Sx, Sxx, Sy, Sxy = x.sum(0), (x * x).sum(0), y.sum(0), (x * y).sum(0)
                with np.errstate(invalid="ignore", divide="ignore"):
                    det = S0 * Sxx - Sx ** 2
                    c = (S0 * Sxy - Sx * Sy) / det
                    k0 = (Sy - c * Sx) / S0
                    sse = (np.where(garde, km - (k0 + c * np.where(garde, P ** n, 0.0)), 0.0) ** 2).sum(0)
                mieux = (S0 >= 6) & (c > 0) & np.isfinite(sse) & (sse < sse_min)
                sse_min[mieux] = sse[mieux]
                for cle, v in (("n", n), ("k0", k0), ("c", c)):
                    meilleur[cle][mieux] = np.broadcast_to(v, (nb_n,))[mieux]
            with np.errstate(invalid="ignore"):
                loi = meilleur["k0"] + meilleur["c"] * P ** meilleur["n"]
                ecart = np.abs(km - loi)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                sigma = 1.4826 * np.nanmedian(np.where(garde, ecart, np.nan), axis=0)
                sigma = np.fmax(sigma, 0.01 * np.nanmedian(np.where(garde, np.abs(loi), np.nan), axis=0))
            nouveau = mesure & (P >= self.pression_min_courbure) & (km > 0) & (ecart <= self.SEUIL_LOI * sigma)
            if np.array_equal(nouveau, garde):
                break
            garde = nouveau
        ok_loi = np.isfinite(meilleur["n"])
        incoherent = avec_p & ok_loi[None, :] & ~garde
        km = np.where(incoherent, loi, km)
        i = self.pole["i_point"]
        info = None
        if ok_loi[i]:
            info = {"k0": float(meilleur["k0"][i]), "c": float(meilleur["c"][i]), "n": float(meilleur["n"][i])}
            print(f"Loi de courbure au point de mesure : κm = {info['k0'] * 1e3:.3g} + {info['c'] * 1e3:.3g}·p^"
                  f"{info['n']:.2f} (1/m, p en {self.unite_pression}) ; {int(incoherent[:, i].sum())} image(s) "
                  f"sur {int(avec_p[:, i].sum())} remplacée(s) par la loi")
        else:
            print("⚠ Loi de courbure : ajustement impossible au point de mesure (trop peu d'images cohérentes) ; "
                  "courbure brute gardée")
        if not ok_loi.all():
            print(f"   {int((~ok_loi).sum())} nœud(s) de la zone sans loi : courbure brute gardée")
        return km, incoherent, info

    # ----- figures -----

    def _finir_figure(self, fig, nom):
        if self.enregistrer_figures:
            fig.savefig(chemin_libre(self.dossier_sortie / nom))
        if self.afficher_figures:
            plt.show()
        plt.close(fig)

    def tracer(self):
        r = self.resultats
        # source corrigée : la ligne 0 est l'état plat (image plane de la rectification), pression mise à 0,
        # E = 0 (référence de E) -> point artificiel, retiré de Uz = f(pression) et de pression = f(E)
        sans_plat = np.ones(len(r["pression"]), dtype=bool)
        if self.est_corrigee:
            sans_plat[0] = False
        ok = np.isfinite(r["uz_max"]) & np.isfinite(r["pression"]) & sans_plat
        quoi = "Uz max" if self.centile >= 100 else f"Uz (centile {self.centile:g})"
        ref = getattr(self, "ref_deplacement", self.reference_deplacement)
        fig, ax = plt.subplots(figsize=(9, 6), layout="constrained")
        ax.plot(r["pression"][ok], r["uz_max"][ok], "o-", ms=3, label=self.source)
        ax.set_ylabel(f"{quoi} (mm, / image {ref})"); ax.set_xlabel(f"Pression ({self.unite_pression})")
        ax.set_title(f"{Path(self.dossier_essai).name} - {self.source}")
        ax.grid(alpha=0.3); ax.legend(fontsize=10)
        self._finir_figure(fig, "Pression_Uz.svg")

        ok_t = np.isfinite(r["temps"])
        fig, ax1 = plt.subplots(figsize=(10, 6), layout="constrained")
        l1 = ax1.plot(r["temps"][ok_t], r["pression"][ok_t], "o-", ms=3, c="tab:blue",
                      label=f"Pression ({self.unite_pression})")
        ax1.set_xlabel("temps (s)"); ax1.set_ylabel(f"Pression ({self.unite_pression})")
        ax2 = ax1.twinx()
        l2 = ax2.plot(r["temps"][ok_t], r["uz_max"][ok_t], "s-", ms=3, c="tab:orange", label=f"{quoi} (mm)")
        ax2.set_ylabel(f"{quoi} (mm)")
        ax1.yaxis.label.set_color("tab:blue")
        ax2.yaxis.label.set_color("tab:orange")
        # déformation au point de mesure : 3e axe, à droite de celui de Uz
        ax3 = ax1.twinx()
        ax3.spines["right"].set_position(("axes", 1.12))
        l3 = []
        ok_e = ok_t & np.isfinite(r["Ezz"])
        if ok_e.any():
            l3 += ax3.plot(r["temps"][ok_e], r["Ezz"][ok_e], "D--", ms=3, lw=1, c="tab:brown", label="Ezz")
        ax3.set_ylabel(f"Déformation E (Green-Lagrange)")
        lignes = l1 + l2 + l3
        ax1.legend(lignes, [l.get_label() for l in lignes], loc="best")
        ax1.set_title(f"{Path(self.dossier_essai).name} - {self.source} : pression, {quoi} et déformation "
                      f"au cours du temps")
        ax1.grid(alpha=0.3)
        self._finir_figure(fig, "Pression_Uz_temps.svg")

        if self.graphe_courbure:                        # optionnel, avant τ = f(E)
            self.tracer_courbure()

        # contrainte τ = f(E), τ et E au même point de mesure ; sans h0 : pression = f(E)
        pole = getattr(self, "pole", None)
        avec_tau = pole is not None and "tau" in pole
        if avec_tau:
            y = self.valeur_point("tau")
            nom_y, quoi, fichier = "τ au point de mesure (MPa)", "τ = f(E)", "Tau_E_centre.svg"
        else:
            y = r["pression"]
            nom_y, quoi, fichier = f"Pression ({self.unite_pression})", "pression = f(E)", "Pression_E_centre.svg"
            print("Courbe τ = f(E) : donner l'épaisseur initiale h0 et un rayon pour la courbure > 0 ; "
                  "pression = f(E) tracée à la place")
        fig, ax = plt.subplots(figsize=(9, 6), layout="constrained")
        for nom, couleur in (("Exx", "tab:blue"), ("Eyy", "tab:orange"), ("Ezz", "tab:green")):
            ok_e = np.isfinite(r[nom]) & np.isfinite(y) & sans_plat
            ax.plot(r[nom][ok_e], y[ok_e], "o-", ms=3, c=couleur, label=nom)
        ax.set_xlabel(f"Déformation de Green-Lagrange E (au point de mesure, moyenne sur {self.rayon_moyenne:g} mm)")
        ax.set_ylabel(nom_y)
        ax.set_title(f"{Path(self.dossier_essai).name} - {self.source} : {quoi}, tache {self.indice_point} "
                     f"(x = {self.centre[0]:.3g} mm, y = {self.centre[1]:.3g} mm)"
                     + (f"\nτ = p R λ / (2 h0) au même point, h0 = {self.epaisseur_initiale:g} mm"
                        if avec_tau else ""), fontsize=10)
        ax.grid(alpha=0.3); ax.legend(fontsize=10)
        self._finir_figure(fig, fichier)

        # même ordonnée en fonction des élongations principales λ1, λ2 et de λeq = sqrt(λ1 λ2)
        fig, ax = plt.subplots(figsize=(9, 6), layout="constrained")
        for nom, couleur, etiquette in (("lambda1", "tab:blue", "λ1 (principale max)"),
                                        ("lambda2", "tab:orange", "λ2 (principale min)"),
                                        ("lambda_eq", "tab:purple", "λeq = √(λ1 λ2)")):
            ok_e = np.isfinite(r[nom]) & np.isfinite(y) & sans_plat
            ax.plot(r[nom][ok_e], y[ok_e], "o-", ms=3, c=couleur, label=etiquette)
        ax.set_xlabel(f"Élongation λ dans le plan tangent (au point de mesure, moyenne sur {self.rayon_moyenne:g} mm)")
        ax.set_ylabel(nom_y)
        ax.set_title(f"{Path(self.dossier_essai).name} - {self.source} : {quoi.replace('(E)', '(λ)')}, tache "
                     f"{self.indice_point} (x = {self.centre[0]:.3g} mm, y = {self.centre[1]:.3g} mm)"
                     + (f"\nτ = p R λ / (2 h0) au même point, h0 = {self.epaisseur_initiale:g} mm"
                        if avec_tau else ""), fontsize=10)
        ax.grid(alpha=0.3); ax.legend(fontsize=10)
        self._finir_figure(fig, fichier.replace("_E_", "_lambda_"))

        if self.graphe_lambda_zz:                       # graphes optionnels
            self.tracer_lambda()
        if self.graphe_pole:
            self.tracer_pole()
        self.tracer_contrainte()
        self.tracer_tout()

    def tracer_pole(self):
        """Pression = f(λ1, λ2) et pression = f(R) : moyenne sur les nœuds à moins de rayon_pole du point de mesure
        (trait) et enveloppe min-max de ces nœuds (bande)."""
        pole = getattr(self, "pole", None)
        if pole is None or "R_moyen" not in pole:
            return
        r = self.resultats
        garde = np.isfinite(r["pression"])
        if self.est_corrigee:
            garde[0] = False                                # état plat : pas de courbure, élongation 1
        p = r["pression"][garde]
        n = len(pole["X0"])
        zone = f"{n} nœud(s) à moins de {self.rayon_pole:g} mm"

        def enveloppe(ax, cle, couleur, nom):
            moy, mini, maxi = _stats_lignes(pole[cle][garde])
            if not np.isfinite(moy).any():
                return False
            ax.fill_betweenx(p, mini, maxi, color=couleur, alpha=0.2, lw=0, label=f"{nom} : enveloppe min-max")
            ax.plot(moy, p, "o-", ms=3, c=couleur, label=f"{nom} : moyenne")
            return True

        fig, (a1, a2) = plt.subplots(1, 2, figsize=(13, 5.5), layout="constrained")
        enveloppe(a1, "lambda_1", "tab:blue", "λ1 (max)")
        enveloppe(a1, "lambda_2", "tab:orange", "λ2 (min)")
        a1.set_xlabel("élongation principale dans le plan λ")
        a1.set_ylabel(f"Pression ({self.unite_pression})")
        a1.grid(alpha=0.3); a1.legend(fontsize=8)
        a1.set_title("Élongations (λ1 ≈ λ2 : biaxial équilibré)", fontsize=10)

        if enveloppe(a2, "R_moyen", "tab:green", "R = 2/(κ1+κ2)"):
            a2.set_xscale("log")                            # faibles pressions : R → ∞ (membrane presque plane)
            a2.legend(fontsize=8)
        else:
            a2.text(0.5, 0.5, "rayon de courbure non calculé\n(voir la console)",
                    ha="center", va="center", transform=a2.transAxes)
        a2.set_xlabel("rayon de courbure R (mm, échelle log)")
        a2.set_ylabel(f"Pression ({self.unite_pression})")
        a2.grid(alpha=0.3, which="both")
        a2.set_title("Rayon de courbure moyen", fontsize=10)
        fig.suptitle(f"{Path(self.dossier_essai).name} - {self.source} : autour du point de mesure (tache "
                     f"{self.indice_point}), {zone}")
        self._finir_figure(fig, "Pole.svg")

    def tracer_courbure(self):
        """Courbure moyenne et pression au point de mesure au cours du temps, et κm = f(pression) avec la loi."""
        if self.valeur_point("kappa_m") is None:
            print("Graphe de courbure : courbure non calculée (rayon pour la courbure = 0)")
            return
        r = self.resultats
        brut = self.valeur_point("kappa_m_brut") * 1e3                 # 1/mm -> 1/m
        retenu = self.valeur_point("kappa_m") * 1e3
        incoh = self.valeur_point("incoherent")
        t, p = r["temps"], r["pression"]
        ok = np.isfinite(t)
        fig, (a1, a2) = plt.subplots(1, 2, figsize=(15, 5.5), layout="constrained",
                                     gridspec_kw={"width_ratios": [1.6, 1]})
        a1.plot(t[ok], brut[ok], ".", ms=4, c="0.6", label="κm mesurée")
        if self.loi_courbure:
            a1.plot(t[ok], retenu[ok], "-", lw=1.5, c="tab:green", label="κm retenue")
            m = ok & incoh
            a1.plot(t[m], brut[m], "x", ms=5, c="tab:red", label=f"incohérente ({int(m.sum())}) : remplacée par la loi")
        a1.axhline(0, c="k", lw=0.6)
        a1.set_xlabel("temps (s)"); a1.set_ylabel("courbure moyenne κm (1/m)")
        a1.grid(alpha=0.3)
        a3 = a1.twinx()
        lp = a3.plot(t[ok], p[ok], "-", lw=1, c="tab:blue", alpha=0.7, label=f"pression ({self.unite_pression})")
        a3.set_ylabel(f"Pression ({self.unite_pression})", color="tab:blue")
        a3.tick_params(axis="y", colors="tab:blue")
        lignes = [l for l in a1.get_lines() if not l.get_label().startswith("_")]
        a1.legend(lignes + lp, [l.get_label() for l in lignes + lp], fontsize=8, loc="upper left")
        a1.set_title("Courbure et pression au cours du temps", fontsize=10)

        okp = np.isfinite(p)
        a2.plot(p[okp], brut[okp], ".", ms=4, c="0.6", label="κm mesurée")
        loi = self.pole.get("loi")
        if self.loi_courbure:
            m = okp & incoh
            a2.plot(p[m], brut[m], "x", ms=5, c="tab:red", label="incohérente")
        if loi:
            pp = np.linspace(0, np.nanmax(p), 200)
            a2.plot(pp, (loi["k0"] + loi["c"] * pp ** loi["n"]) * 1e3, "-", c="tab:green",
                    label=f"loi κ0 + c·p^n (n = {loi['n']:.2f})")
        if self.pression_min_courbure > 0:
            a2.axvline(self.pression_min_courbure, c="0.4", ls="--", lw=0.8, label="pression min.")
        a2.axhline(0, c="k", lw=0.6)
        a2.set_xlabel(f"Pression ({self.unite_pression})"); a2.set_ylabel("courbure moyenne κm (1/m)")
        a2.grid(alpha=0.3); a2.legend(fontsize=8)
        a2.set_title("Courbure en fonction de la pression", fontsize=10)
        fig.suptitle(f"{Path(self.dossier_essai).name} - {self.source} : courbure au point de mesure (tache "
                     f"{self.indice_point}), surface ajustée sur {self.rayon_pole:g} mm")
        self._finir_figure(fig, "Courbure_temps.svg")

    def tracer_contrainte(self):
        """Contrainte au point de mesure en fonction du temps : τ = p R λ / (2 h0) (et σ de Cauchy pour comparer)."""
        if self.valeur_point("tau") is None:
            return
        r = self.resultats
        ok = np.isfinite(r["temps"])
        fig, ax = plt.subplots(figsize=(10, 6), layout="constrained")
        ax.plot(r["temps"][ok], self.valeur_point("tau")[ok], "o-", ms=3, lw=1.6, c="tab:red",
                label="τ = p R λ / (2 h0) (PK1)")
        ax.plot(r["temps"][ok], self.valeur_point("sigma_cauchy")[ok], "s--", ms=3, lw=1.2, c="0.45",
                label="σ = p R λ² / (2 h0) (Cauchy)")
        ax2 = ax.twinx()                                     # pression en fond, pour repère
        ax2.plot(r["temps"][ok], r["pression"][ok], c="tab:blue", lw=0.8, alpha=0.5)
        ax2.set_ylabel(f"Pression ({self.unite_pression})", color="tab:blue")
        ax2.tick_params(axis="y", colors="tab:blue")
        ax.set_xlabel("temps (s)")
        ax.set_ylabel("Contrainte (MPa)")
        ax.grid(alpha=0.3); ax.legend(fontsize=9, loc="upper left")
        ax.set_title(f"{Path(self.dossier_essai).name} - {self.source} : contrainte au point de mesure "
                     f"(tache {self.indice_point}), h0 = {self.epaisseur_initiale:g} mm")
        self._finir_figure(fig, "Contrainte_temps.svg")

    def tracer_lambda(self):
        """λzz = f(λxx) et λzz = f(λyy) au point de mesure, avec la courbe y = 1/x².

        λii = sqrt(1 + 2 Eii) = sqrt(Cii) : élongation de la fibre matérielle de direction i.
        Par construction (incompressibilité), λzz = 1 / J = 1 / (λ1 λ2) ; en équibiaxial (λxx = λyy,
        sans cisaillement xy) les points sont donc sur y = 1/x².
        """
        r = self.resultats
        with np.errstate(invalid="ignore"):
            lam = {nom: np.sqrt(1 + 2 * r[f"E{nom}"]) for nom in ("xx", "yy", "zz")}
        fig, ax = plt.subplots(figsize=(9, 6), layout="constrained")
        xs = []
        for nom, couleur in (("xx", "tab:blue"), ("yy", "tab:orange")):
            ok = np.isfinite(lam[nom]) & np.isfinite(lam["zz"])
            ax.plot(lam[nom][ok], lam["zz"][ok], "o-", ms=3, c=couleur, label=f"λzz = f(λ{nom})")
            xs.append(lam[nom][ok])
        xs = np.concatenate(xs) if xs else np.array([])
        if xs.size:
            a, b = xs.min(), xs.max()
            marge = 0.05 * (b - a) if b > a else 0.05
            x = np.linspace(max(a - marge, 1e-3), b + marge, 300)
            ax.plot(x, 1 / x ** 2, "--", c="0.4", lw=1.2, label="y = 1/x²  (équibiaxial incompressible)")
        ax.set_xlabel("λxx, λyy")
        ax.set_ylabel("λzz")
        ax.set_title(f"{Path(self.dossier_essai).name} - {self.source} : λzz = f(λxx), f(λyy), "
                     f"tache {self.indice_point}")
        ax.grid(alpha=0.3); ax.legend(fontsize=10)
        self._finir_figure(fig, "Lambda_zz.svg")

    def tracer_tout(self):
        """« Plot all » : tout en fonction du temps (temps des images), tableau de 3 x 2 graphes.

            capteur (pression, débits, un axe chacun)  |  Exx, Eyy, Ezz au point de mesure
            Ux, Uy, Uz du point de mesure              |  élongations λ1, λ2 au point de mesure
            rayon de courbure R au point de mesure     |  contrainte τ au point de mesure
        λ, R et τ : au nœud du point de mesure (le même que pour E) ; graphe laissé vide avec un message
        si elles ne sont pas calculées. Le temps du capteur est ramené
        au temps des images (t − décalage).
        """
        r = self.resultats
        c = getattr(self, "capteur", None) or self.lire_capteur()
        noms = c.get("noms", {})
        t_c = c["t"] - self.decalage_temps
        ok_t = np.isfinite(r["temps"])
        t = r["temps"][ok_t]
        titre = f"{Path(self.dossier_essai).name} - {self.source}"
        point = (f"tache {self.indice_point} (x = {self.centre[0]:.3g} mm, y = {self.centre[1]:.3g} mm)"
                 if getattr(self, "centre", None) else f"tache {self.indice_point}")
        pole = getattr(self, "pole", None)

        fig, axes = plt.subplots(3, 2, figsize=(17, 12), sharex=True, layout="constrained")
        (ax_p, ax_e), (ax_u, ax_l), (ax_r, ax_t) = axes
        # --- capteur : un axe par grandeur ---
        courbes = []
        lp = ax_p.plot(t_c, c["pression"], "-", lw=1.2, c="tab:blue",
                       label=f"{noms.get('pression', 'Pression')} ({self.unite_pression})")
        ax_p.plot(t, r["pression"][ok_t], "o", ms=3, c="tab:blue")      # pression interpolée aux images
        ax_p.set_ylabel(lp[0].get_label(), color="tab:blue")
        ax_p.tick_params(axis="y", colors="tab:blue")
        courbes += lp
        decal = 0
        for cle, defaut, couleur in (("debit_volumique", "Débit volumique", "tab:red"),
                                     ("debit_massique", "Débit massique", "tab:green")):
            if cle not in c:
                continue
            ax = ax_p.twinx()
            if decal:
                ax.spines["right"].set_position(("axes", 1 + 0.14 * decal))
            decal += 1
            l = ax.plot(t_c, c[cle], "-", lw=1.2, c=couleur, label=noms.get(cle, defaut))
            ax.set_ylabel(l[0].get_label(), color=couleur)
            ax.tick_params(axis="y", colors=couleur)
            ax.spines["right"].set_color(couleur)
            courbes += l
        ax_p.legend(courbes, [l.get_label() for l in courbes], loc="upper left", fontsize=8)
        ax_p.grid(alpha=0.3)
        ax_p.set_title("Capteur", fontsize=10)

        # --- E de Green-Lagrange au point de mesure ---
        for nom, couleur in (("Exx", "tab:blue"), ("Eyy", "tab:orange"), ("Ezz", "tab:green")):
            ax_e.plot(t, r[nom][ok_t], "o-", ms=3, c=couleur, label=nom)
        ax_e.set_ylabel("E (Green-Lagrange)")
        ax_e.set_title(f"Déformation au point de mesure : {point}", fontsize=10)
        ax_e.grid(alpha=0.3); ax_e.legend(fontsize=8, loc="upper left")

        # --- déplacement de la même tache ---
        ref = getattr(self, "ref_deplacement", self.reference_deplacement)
        for nom, couleur in (("Ux", "tab:blue"), ("Uy", "tab:orange"), ("Uz", "tab:green")):
            if nom in r:
                ax_u.plot(t, r[nom][ok_t], "o-", ms=3, c=couleur, label=nom)
        ax_u.set_ylabel("U (mm)")
        ax_u.set_title(f"Déplacement du point de mesure (/ image {ref})", fontsize=10)
        ax_u.grid(alpha=0.3); ax_u.legend(fontsize=8, loc="upper left")

        # --- grandeurs au point de mesure (même nœud que E) ---
        def trace_pole(ax, cle, couleur, nom):
            v = self.valeur_point(cle)
            if v is None or not np.isfinite(v[ok_t]).any():
                return False
            ax.plot(t, v[ok_t], "o-", ms=3, c=couleur, label=nom)
            return True

        def manque(ax, texte):
            ax.text(0.5, 0.5, texte, ha="center", va="center", transform=ax.transAxes, color="0.4")

        if trace_pole(ax_l, "lambda_1", "tab:blue", "λ1 (max)") | trace_pole(ax_l, "lambda_2", "tab:orange", "λ2 (min)"):
            ax_l.legend(fontsize=8, loc="upper left")
        else:
            manque(ax_l, "élongations non calculées\n(rayon pour la courbure = 0)")
        ax_l.set_ylabel("élongation λ")
        ax_l.set_title("Élongations principales au point de mesure", fontsize=10)
        ax_l.grid(alpha=0.3)

        if trace_pole(ax_r, "R_moyen", "tab:green", "R = 2/(κ1+κ2)"):
            ax_r.set_yscale("log")
            ax_r.legend(fontsize=8, loc="upper right")
        else:
            manque(ax_r, "rayon de courbure non calculé\n(voir la console)")
        ax_r.set_ylabel("R (mm, échelle log)")
        ax_r.set_title("Rayon de courbure au point de mesure", fontsize=10)
        ax_r.grid(alpha=0.3, which="both")

        if trace_pole(ax_t, "tau", "tab:red", "τ = p R λ / (2 h0)"):
            trace_pole(ax_t, "sigma_cauchy", "0.45", "σ = p R λ² / (2 h0)  (Cauchy)")
            ax_t.legend(fontsize=8, loc="upper left")
        else:
            manque(ax_t, "contrainte non calculée\n(donner l'épaisseur initiale h0)")
        ax_t.set_ylabel("contrainte (MPa)")
        ax_t.set_title("Contrainte au point de mesure" + (f" (h0 = {self.epaisseur_initiale:g} mm)"
                                               if self.epaisseur_initiale else ""), fontsize=10)
        ax_t.grid(alpha=0.3)

        for ax in (ax_r, ax_t):
            ax.set_xlabel("temps (s)")
            ax.xaxis.set_tick_params(labelbottom=True)
        fig.suptitle(f"{titre} : au cours du temps")
        self._finir_figure(fig, "Tout_temps.svg")