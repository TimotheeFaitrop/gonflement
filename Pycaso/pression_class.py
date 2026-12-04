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
    <essai>/pression/<source>/            pression_uz.txt (avec Exx, Eyy, Ezz au centre) et figures (sortie)
"""
import glob
import os
import time
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

from Pycaso.deformation_class import Deformation
from Pycaso.reconstruction_class import Detect3D

FICHIER_CORRECTION = "correction_infos.json"      # présent dans une source corrigée (image 0 = état plat)


def numero_image(chemin):
    """Numéro de l'image, lu au début de son nom (000012_4.567.tiff -> 12)."""
    try:
        return int(os.path.basename(chemin).split("_")[0])
    except ValueError:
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
                                                    # absolu ou relatif au dossier d'exécution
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
                 reference_deplacement=None,  # Uz = z − z(image de référence) ; None = 1re photo de la plage
                                              # de temps ; 0 = état plat si source corrigée
                 centile=100.0,             # 100 = maximum ; 99 ou 99.5 : moins sensible à une tache isolée
                 inverser_z=None,           # None = auto (dôme vers le haut) ; voir Deformation
                 exclusions_manuelles=True, # retirer les taches exclues à la main (retouche_gui)
                 # --- Déformation au centre du dôme (E de Green-Lagrange) ---
                 point_centre=None,         # tache où E est lue (indice de colonne de X3d, voir choisir_point) ;
                                            # None = la tache la plus proche du centre de la zone initiale
                 taille_grille=100,         # grille de la classe Deformation
                 interpolation_deformation="rbf",   # "rbf", "rbf_polynome" ou "griddata" ; voir Deformation
                 # --- Résultats ---
                 enregistrer_resultats=True,
                 enregistrer_figures=True,
                 afficher_figures=True):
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
        self.enregistrer_resultats = enregistrer_resultats
        self.enregistrer_figures = enregistrer_figures
        self.afficher_figures = afficher_figures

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
        """Nom seul (data_ali.txt) : dans le dossier de l'essai ; sinon le chemin tel quel."""
        p = Path(self.fichier_pression)
        return p if p.is_absolute() or p.parent != Path(".") else Path(self.dossier_essai) / p

    @property
    def est_corrigee(self):
        return (self.dossier_source / FICHIER_CORRECTION).is_file()

    def images_essai(self):
        """Images de l'essai (video_extenso_left), triées par numéro ; les masques et photo_init sont ignorés."""
        d = Path(self.dossier_essai) / self.DOSSIER_IMAGES
        return sorted(glob.glob(str(d / "[0-9]*")), key=numero_image)

    def lire_pression(self):
        """(temps, pression) du capteur, triés par temps ; pression relative à la 1re mesure si demandé."""
        donnees = np.loadtxt(self.chemin_pression, delimiter=self.separateur or None, skiprows=self.lignes_entete,
                             ndmin=2)
        t, p = donnees[:, self.colonne_temps], donnees[:, self.colonne_pression]
        if self.pression_relative:
            p = p - p[0]                                 # 1re mesure dans l'ordre du fichier, comme getuzpress
        ordre = np.argsort(t)
        return t[ordre], p[ordre]

    def lire_capteur(self):
        """Toutes les mesures du capteur, triées par temps (même lecture que lire_pression).

        Renvoie un dict : "t", "pression" (relative si demandé), et, si leur colonne existe,
        "debit_volumique", "debit_massique" ; "noms" : nom de chaque grandeur lu dans l'en-tête.
        """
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
        nb = len(d.X)
        E = np.full((nb, 3), np.nan)
        lignes = range(nb) if lignes is None else list(lignes)
        for i, k in enumerate(lignes):
            print(f"Déformation au point {j} : image {i + 1} / {len(lignes)}", end="\r")
            E[k] = np.diag(d.calculer(k)["E"][ic, jc])
        print()
        return centre, E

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
                "Ux": U[:, 0], "Uy": U[:, 1], "Uz": U[:, 2]}
        self.resultats = {k: v[garde] for k, v in tout.items()}      # seulement les images de la plage
        numeros, temps, pression, uz_max = (self.resultats[k] for k in ("image", "temps", "pression", "uz_max"))
        E, U = E[garde], U[garde]
        if self.enregistrer_resultats or self.enregistrer_figures:
            self.dossier_sortie.mkdir(parents=True, exist_ok=True)
        if self.enregistrer_resultats:
            np.savetxt(self.dossier_sortie / "pression_uz.txt",
                       np.column_stack((numeros, temps, pression, uz_max, E, U)),
                       fmt=["%d"] + ["%.6g"] * 9,
                       header=f"image temps_s pression_{self.unite_pression} uz_max_mm "
                              f"Exx Eyy Ezz Ux_mm Uy_mm Uz_mm (tache {self.indice_point} : x={self.centre[0]:.4g} "
                              f"y={self.centre[1]:.4g} mm ; U / image {self.ref_deplacement}"
                              + (f" ; plage {self.texte_plage()} (temps capteur)" if self.plage_limitee else "")
                              + ")")
            print(f"Tableau enregistré : {self.dossier_sortie / 'pression_uz.txt'}")
        if self.enregistrer_figures or self.afficher_figures:
            self.tracer()
        return self.resultats

    # ----- figures -----

    def _finir_figure(self, fig, nom):
        if self.enregistrer_figures:
            fig.savefig(self.dossier_sortie / nom)
        if self.afficher_figures:
            plt.show()
        plt.close(fig)

    def tracer(self):
        r = self.resultats
        ok = np.isfinite(r["uz_max"]) & np.isfinite(r["pression"])
        quoi = "Uz max" if self.centile >= 100 else f"Uz (centile {self.centile:g})"
        fig, ax = plt.subplots(figsize=(9, 6), layout="constrained")
        ax.plot(r["pression"][ok], r["uz_max"][ok], "o-", ms=3, label=self.source)
        ax.set_ylabel(f"{quoi} (mm)"); ax.set_xlabel(f"Pression ({self.unite_pression})")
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
 
        # pression = f(E) au point central du dôme
        fig, ax = plt.subplots(figsize=(9, 6), layout="constrained")
        for nom, couleur in (("Exx", "tab:blue"), ("Eyy", "tab:orange"), ("Ezz", "tab:green")):
            ok_e = np.isfinite(r[nom]) & np.isfinite(r["pression"])
            ax.plot(r[nom][ok_e], r["pression"][ok_e], "o-", ms=3, c=couleur, label=nom)
        ax.set_xlabel("Déformation de Green-Lagrange E (au point de mesure)")
        ax.set_ylabel(f"Pression ({self.unite_pression})")
        ax.set_title(f"{Path(self.dossier_essai).name} - {self.source} : pression = f(E), tache {self.indice_point} "
                     f"(x = {self.centre[0]:.3g} mm, y = {self.centre[1]:.3g} mm)")
        ax.grid(alpha=0.3); ax.legend(fontsize=10)
        self._finir_figure(fig, "Pression_E_centre.svg")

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
        """« Plot all » : tout en fonction du temps (temps des images).

        Haut : pression, débit volumique et débit massique du capteur (toutes les mesures), chacun sur son
        axe ; pression aux images en points. Milieu : Exx, Eyy, Ezz au point de mesure. Bas : Ux, Uy, Uz
        de la même tache. Le temps du capteur est ramené au temps des images (t − décalage).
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

        fig, (ax_p, ax_e, ax_u) = plt.subplots(3, 1, figsize=(12, 11), sharex=True, layout="constrained",
                                               gridspec_kw={"height_ratios": (1.3, 1, 1)})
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
                ax.spines["right"].set_position(("axes", 1 + 0.09 * decal))
            decal += 1
            l = ax.plot(t_c, c[cle], "-", lw=1.2, c=couleur, label=noms.get(cle, defaut))
            ax.set_ylabel(l[0].get_label(), color=couleur)
            ax.tick_params(axis="y", colors=couleur)
            ax.spines["right"].set_color(couleur)
            courbes += l
        ax_p.legend(courbes, [l.get_label() for l in courbes], loc="upper left", fontsize=9)
        ax_p.grid(alpha=0.3)
        ax_p.set_title(f"{titre} : capteur, déformation et déplacement au cours du temps")

        # --- E de Green-Lagrange au point de mesure ---
        for nom, couleur in (("Exx", "tab:blue"), ("Eyy", "tab:orange"), ("Ezz", "tab:green")):
            ax_e.plot(t, r[nom][ok_t], "o-", ms=3, c=couleur, label=nom)
        ax_e.set_ylabel("E (Green-Lagrange)")
        ax_e.set_title(f"Déformation au point de mesure : {point}", fontsize=10)
        ax_e.grid(alpha=0.3); ax_e.legend(fontsize=9, loc="upper left")

        # --- déplacement de la même tache ---
        ref = getattr(self, "ref_deplacement", self.reference_deplacement)
        for nom, couleur in (("Ux", "tab:blue"), ("Uy", "tab:orange"), ("Uz", "tab:green")):
            if nom in r:
                ax_u.plot(t, r[nom][ok_t], "o-", ms=3, c=couleur, label=nom)
        ax_u.set_ylabel("U (mm)")
        ax_u.set_xlabel("temps (s)")
        ax_u.set_title(f"Déplacement du point de mesure (/ image {ref})", fontsize=10)
        ax_u.grid(alpha=0.3); ax_u.legend(fontsize=9, loc="upper left")
        self._finir_figure(fig, "Tout_temps.svg")