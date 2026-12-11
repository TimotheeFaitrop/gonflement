"""Champs de déformation à partir des positions 3D reconstruites (X3d, Y3d, Z3d).

Remplace getdef.py. Les positions des taches sont interpolées sur une grille régulière
construite sur la configuration initiale (image 0) ; on en déduit, pour chaque image traitée :

    U    déplacement (x, y, z)                       Ux, Uy, Uz
    F1   gradient surfacique 3x2 (dérivées en X, Y)
    J    rapport de surfaces det U1 = |dr/dX ^ dr/dY|  (U1 = sqrt(F1ᵀF1))
    F    gradient 3x3 : [F1 | n / J]                 (incompressibilité : λ3 = 1 / (λ1 λ2))
    C    Cauchy-Green droit FᵀF
    E    Green-Lagrange ½ (C − I)
    H    Hencky lagrangien ½ ln(FᵀF)
    LE   Hencky eulérien ½ ln(FFᵀ)                   (« LE » d'Abaqus)
    I1, I2  invariants de C
    K2   norme de la partie déviatorique de H : sqrt(dev(H) : dev(H)), dev(H) = H − tr(H)/3 I
    K3   3 sqrt(6) det(dev(H)) / K2³   (−1 ≤ K3 ≤ 1 : type de sollicitation)
    h    épaisseur h0 · λ3 = h0 / J        (incompressibilité ; h0 = épaisseur à l'image 0)

Cartographie K3 = f(K2) (option carte_k3_k2, tracée après toutes les autres figures) :
    la zone initiale est découpée en mini-zones carrées de taille_zone x taille_zone points de grille ;
    pour chaque image de l'intervalle carte_images et chaque mini-zone, H est moyenné sur la zone
    puis K2 et K3 en sont déduits. Les couples (K2, K3) de toutes les images et de toutes les zones
    sont comptés dans un histogramme 2D (K2 > 0 en abscisse, −1 ≤ K3 ≤ 1 en ordonnée), tracé en
    fréquence avec une échelle de couleur logarithmique.

Profils radiaux (option profils, tracés après les cartes) :
    pour chaque courbe (grandeur, composante, image), la valeur est moyennée sur des anneaux concentriques
    autour de l'axe (tache point_axe, par défaut la plus proche du centre de la zone initiale), en fonction
    du rayon r dans la configuration initiale (de 0 au rayon de l'échantillon, le même pour toutes les
    images), ou (abscisse "angle", au choix pour chaque graphique) de l'angle φ sous lequel le point est vu depuis le point central
    du plan initial, compté depuis la verticale (normale au plan des taches de l'image 0) : φ = 0 au pôle,
    90° dans le plan initial (bord du mors). φ utilise la position actuelle de chaque point (dôme reconstruit
    à l'image tracée) : les anneaux d'angle sont donc différents d'une image à l'autre. La plage d'incertitude est l'écart-type (ou le min-max) des valeurs de l'anneau, c'est-à-dire
    la variation selon θ. Composantes polaires disponibles : rr, θθ, rθ (tenseurs), radiale (vecteurs).

Organisation des dossiers (dossier_essai = ex. Expériences/<date>/essai1) :
    <essai>/reconstruction/<source>/   X3d.txt, Y3d.txt, Z3d.txt (entrée, source = Lpform_4, nZ_12...)
    <essai>/deformation/<source>/      champs_<n>.npz et figures (sortie)
"""
import os
import time
import warnings
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LogNorm
from scipy.interpolate import RBFInterpolator, Rbf, griddata

from Pycaso.reconstruction_class import Detect3D
from Pycaso.fichiers import chemin_libre


class Deformation:
    """Champs de déformation (F, E, H, LE...) d'un essai, pour les images choisies."""

    # nom : (titre, nature) ; nature = "tenseur" (3x3), "vecteur" (x, y, z) ou "scalaire"
    GRANDEURS = {
        "U":  ("Déplacement (mm)", "vecteur"),
        "F":  ("Gradient de la transformation F", "tenseur"),
        "C":  ("Cauchy-Green droit C = tF.F", "tenseur"),
        "E":  ("Green-Lagrange E = ½(C − I)", "tenseur"),
        "H":  ("Hencky lagrangien ½ ln(tF.F)", "tenseur"),
        "LE": ("Hencky eulérien ½ ln(F.tF) (LE Abaqus)", "tenseur"),
        "J":  ("Rapport de surfaces J = det U1", "scalaire"),
        "I1": ("Premier invariant I1 = tr C", "scalaire"),
        "I2": ("Second invariant I2", "scalaire"),
        "K2": ("Invariant K2 = sqrt(dev(H):dev(H))", "scalaire"),
        "K3": ("Invariant K3 = 3√6 det(dev(H)) / K2³", "scalaire"),
        "h":  ("Épaisseur h = h0 / J (mm)", "scalaire"),
    }
    COMPOSANTES = {"xx": (0, 0), "yy": (1, 1), "zz": (2, 2),
                   "xy": (0, 1), "xz": (0, 2), "yz": (1, 2),
                   "yx": (1, 0), "zx": (2, 0), "zy": (2, 1)}
    # yx, zx, zy : utiles seulement pour F (non symétrique) ; ignorées pour les tenseurs symétriques
    NON_SYMETRIQUES = ("yx", "zx", "zy")
    TENSEURS_NON_SYMETRIQUES = ("F",)
    # interpolation : fonctions de base radiale proposées (la première est la valeur par défaut)
    #   rbf          : scipy Rbf, comme getdef.py ; ne reproduit pas exactement un champ linéaire
    #   rbf_polynome : RBFInterpolator + polynôme de degré 1 : plus précis, option voisins pour la vitesse
    #   griddata     : interpolation linéaire par triangles (rapide, gradients constants par triangle)
    INTERPOLATIONS = {
        "rbf": ("linear", "cubic", "thin_plate", "multiquadric", "inverse", "gaussian", "quintic"),
        "rbf_polynome": ("thin_plate_spline", "cubic", "linear", "quintic"),
        "griddata": (),
    }
    MASQUES = ("disque", "enveloppe", "aucun")
    # profils radiaux : composantes proposées selon la nature de la grandeur
    COMPOSANTES_POLAIRES = ("rr", "θθ", "rθ")
    COMPOSANTES_VECTEUR = ("x", "y", "z", "radiale", "norme")
    INCERTITUDES = ("ecart-type", "min-max", "aucune")
    ABSCISSES = ("rayon", "angle")

    VIGNETTES_PAR_LIGNE = 3
    
    SOUS_DOSSIER_ENTREE = Detect3D.SOUS_DOSSIER_SORTIE    # "reconstruction"
    SOUS_DOSSIER_SORTIE = "deformation"
    FICHIERS = ("X3d.txt", "Y3d.txt", "Z3d.txt")
    SOURCE_DEFAUT = "Lpform_4"

    def __init__(self,
                 # --- Essai à traiter ---
                 dossier_essai=None,        # ex. ../../Expériences/2026_10_29/essai1 ; None = <aujourd'hui>/essai1
                 source=None,               # sous-dossier de reconstruction/ (Lpform_4, nZ_12...) ; None = le premier trouvé
                 # --- Calcul ---
                 taille_grille=100,         # nombre de points de la grille par côté
                 interpolation="rbf",       # "rbf" (comme getdef.py), "rbf_polynome" (plus précis) ou "griddata"
                 fonction_rbf=None,         # fonction de base radiale ; None = la première de INTERPOLATIONS
                 lissage=0.0,               # lissage des RBF (0 = passe exactement par les taches)
                 voisins=0,                 # rbf_polynome : nb de taches voisines utilisées (0 = toutes)
                 masque="disque",           # "disque", "enveloppe" (des taches) ou "aucun"
                 rayon_masque=1.0,          # rayon du disque / demi-largeur de la zone initiale
                 inverser_z=None,           # changer le signe de Z : None = auto (dôme vers le haut), True / False
                 exclusions_manuelles=True, # retirer les taches exclues à la main (retouche_gui)
                 epaisseur_initiale=None,   # h0 (mm) : épaisseur de la membrane à l'image 0 (état plat si
                                            # source corrigée, sinon état serré) ; None = épaisseur non calculée
                 # --- Images et figures ---
                 images=(-1,),              # indices des images traitées (-1 = dernière)
                 grandeurs=(),          # grandeurs tracées (clés de GRANDEURS)
                 composantes=("xx", "yy", "zz"),   # composantes tracées des tenseurs
                 colormap="viridis",        # colormap de toutes les figures (nom matplotlib : "plasma", "coolwarm", "RdBu_r"...) ;
                                            # sur une page, toutes les vignettes partagent la même échelle et une seule barre
                 nuage_3d=False,           # tracer aussi le nuage de points 3D
                 nuage_deplacement=True,    # nuage 3D : tracer z − z(image de référence) plutôt que z
                 reference_deplacement=0,   # image de référence des déplacements U (et du nuage 3D) ;
                                            # les déformations sont toujours calculées / image 0.
                                            # Source corrigée : 0 = état plat, 1 = état serré
                 enregistrer_champs=True,   # champs_<n>.npz : tous les champs de l'image n
                 enregistrer_figures=True,  # figures en .svg
                 afficher_figures=True,     # ouvrir les figures à l'écran
                 # --- Cartographie K3 = f(K2) (après toutes les autres figures) ---
                 carte_k3_k2=False,         # tracer la fréquence (échelle log) des couples (K2, K3)
                 carte_images=(0, -1, 1),   # intervalle d'images : (première, dernière incluse, pas) ; -1 = dernière
                 taille_zone=1,             # côté d'une mini-zone, en points de grille (1 = chaque point, comme les cartes K2 / K3)
                 bins_k2=150,                # résolution de l'histogramme : nombre de cases sur l'axe K2 (n'a rien de spatial)
                 bins_k3=150,               # idem sur l'axe K3 (entre -1 et 1)
                 # --- Profils radiaux (après les cartes) ---
                 profils=(),                # courbes : (grandeur, composante, image[, graphe[, abscisse]]) ;
                                            # composante "" pour un scalaire, "x".."norme"/"radiale" pour U,
                                            # "xx".."rθ" pour un tenseur ; graphe : numéro du graphique (sans
                                            # numéro : un graphique par grandeur et composante) ; abscisse :
                                            # "rayon" ou "angle" (défaut : profil_abscisse), la même pour toutes
                                            # les courbes d'un graphique
                 profil_anneaux=30,         # nombre d'anneaux entre r = 0 et le rayon de l'échantillon
                 profil_incertitude="ecart-type",   # plage tracée : "ecart-type", "min-max" ou "aucune"
                 profil_abscisse="rayon",   # abscisse par défaut des courbes : "rayon" (r initial, mm) ou "angle"
                                            # (φ depuis la verticale, vu du point central du plan initial, °)
                 point_axe=None):           # tache du centre (colonne de X3d) ; None = la plus proche du centre
                                            # de la zone initiale (comme le script 8)
        for nom, val, choix in (("interpolation", interpolation, self.INTERPOLATIONS),
                                ("masque", masque, self.MASQUES)):
            if val not in choix:
                raise ValueError(f"{nom} inconnu(e) : {val} (choix : {', '.join(choix)})")
        fonctions = self.INTERPOLATIONS[interpolation]
        if fonction_rbf is None:
            fonction_rbf = fonctions[0] if fonctions else ""
        elif fonctions and fonction_rbf not in fonctions:
            raise ValueError(f"Fonction {fonction_rbf} impossible avec {interpolation} "
                             f"(choix : {', '.join(fonctions)})")
        inconnues = [g for g in grandeurs if g not in self.GRANDEURS]
        inconnues += [c for c in composantes if c not in self.COMPOSANTES]
        if inconnues:
            raise ValueError(f"Grandeurs / composantes inconnues : {inconnues}")
        if epaisseur_initiale is not None and not float(epaisseur_initiale) > 0:
            raise ValueError("epaisseur_initiale : épaisseur h0 > 0 attendue (mm)")
        if "h" in grandeurs and epaisseur_initiale is None:
            raise ValueError("Grandeur h (épaisseur) : donner epaisseur_initiale (h0, mm)")
        self.dossier_essai = dossier_essai or Detect3D.chemin_par_defaut(time.strftime("%Y_%m_%d"))
        if source is None:
            dispo = self.sources_disponibles()
            source = dispo[0] if dispo else self.SOURCE_DEFAUT
        self.source = source
        self.taille_grille = int(taille_grille)
        self.interpolation = interpolation
        self.fonction_rbf = fonction_rbf
        self.lissage = lissage
        self.voisins = int(voisins)
        self.masque = masque
        self.rayon_masque = rayon_masque
        self.inverser_z = inverser_z
        self.exclusions_manuelles = exclusions_manuelles
        self.epaisseur_initiale = None if epaisseur_initiale is None else float(epaisseur_initiale)
        self.images = tuple(images)
        self.grandeurs = tuple(grandeurs)
        self.composantes = tuple(composantes)
        self.nuage_3d = nuage_3d
        self.nuage_deplacement = nuage_deplacement
        self.reference_deplacement = int(reference_deplacement)
        self.enregistrer_champs = enregistrer_champs
        self.enregistrer_figures = enregistrer_figures
        self.afficher_figures = afficher_figures
        carte_images = tuple(int(n) for n in carte_images)
        if len(carte_images) != 3 or carte_images[2] < 1:
            raise ValueError("carte_images : (première, dernière, pas) avec un pas ≥ 1")
        if int(taille_zone) < 1:
            raise ValueError("taille_zone : au moins 1 point de grille")
        if int(bins_k2) < 2 or int(bins_k3) < 2:
            raise ValueError("bins_k2 et bins_k3 : au moins 2 cases")
        try:
            plt.get_cmap(colormap)
        except ValueError:
            raise ValueError(f"colormap inconnue : {colormap!r} (noms matplotlib : viridis, plasma, coolwarm, "
                             "RdBu_r, gray... ; ajouter _r pour inverser)") from None
        self.colormap = colormap
        self.carte_k3_k2 = bool(carte_k3_k2)
        self.carte_images = carte_images
        self.taille_zone = int(taille_zone)
        self.bins_k2 = int(bins_k2)
        self.bins_k3 = int(bins_k3)
        self.carte = None
        if profil_abscisse not in self.ABSCISSES:
            raise ValueError(f"profil_abscisse : {', '.join(self.ABSCISSES)}")
        self.profils = tuple((str(p[0]), str(p[1] or ""), int(p[2]),
                              int(p[3]) if len(p) > 3 and p[3] is not None else None,
                              str(p[4]) if len(p) > 4 and p[4] else profil_abscisse) for p in profils)
        par_graphe = {}
        for g, c, _, graphe, abscisse in self.profils:
            if abscisse not in self.ABSCISSES:
                raise ValueError(f"Profil : abscisse {abscisse!r} inconnue ({', '.join(self.ABSCISSES)})")
            if graphe is not None and par_graphe.setdefault(graphe, abscisse) != abscisse:
                raise ValueError(f"Profils : le graphe {graphe} mélange les abscisses "
                                 f"{par_graphe[graphe]} et {abscisse} (une seule par graphe)")
        for g, c, _, _, _ in self.profils:
            if g not in self.GRANDEURS:
                raise ValueError(f"Profil : grandeur inconnue {g}")
            if c not in self.composantes_profil(g):
                raise ValueError(f"Profil : composante {c!r} impossible pour {g} "
                                 f"(choix : {', '.join(self.composantes_profil(g)) or 'aucune'})")
            if g == "h" and epaisseur_initiale is None:
                raise ValueError("Profil de h (épaisseur) : donner epaisseur_initiale (h0, mm)")
        if int(profil_anneaux) < 2:
            raise ValueError("profil_anneaux : au moins 2 anneaux")
        if profil_incertitude not in self.INCERTITUDES:
            raise ValueError(f"profil_incertitude : {', '.join(self.INCERTITUDES)}")
        self.profil_anneaux = int(profil_anneaux)
        self.profil_incertitude = profil_incertitude
        self.profil_abscisse = profil_abscisse
        self.point_axe = None if point_axe is None else int(point_axe)
        self.resultats_profils = None

    RESULTATS = ("X", "Y", "Z", "grille", "champs", "z_inverse",  "_r_ref", "carte", "resultats_profils")

    def parametres(self):
        """Paramètres sous forme de dictionnaire (pour affichage)."""
        return {k: v for k, v in vars(self).items() if k not in self.RESULTATS}

    # ----- chemins -----

    @property
    def dossier_reconstruction(self):
        return Path(self.dossier_essai) / self.SOUS_DOSSIER_ENTREE

    @property
    def dossier_entree(self):
        """<essai>/reconstruction/<source> : X3d.txt, Y3d.txt, Z3d.txt."""
        return self.dossier_reconstruction / self.source

    @property
    def dossier_sortie(self):
        """<essai>/deformation/<source>."""
        return Path(self.dossier_essai) / self.SOUS_DOSSIER_SORTIE / self.source

    def _complet(self, dossier):
        return all((dossier / f).is_file() for f in self.FICHIERS)

    def sources_disponibles(self):
        """Sous-dossiers de reconstruction/ contenant X3d, Y3d et Z3d."""
        d = self.dossier_reconstruction
        if not d.is_dir():
            return []
        return sorted(c.name for c in d.iterdir() if c.is_dir() and self._complet(c))

    def infos(self):
        """(nombre d'images, nombre de points) de X3d.txt, sans tout charger ; None si absent."""
        if not self._complet(self.dossier_entree):
            return None
        with open(self.dossier_entree / "X3d.txt") as f:
            premiere = f.readline()
            nb = 1 + sum(1 for ligne in f if ligne.strip())
        return nb, len(premiere.split())

    # ----- point d'entrée -----

    def lancer(self):
        """Calcule les champs des images demandées, les enregistre et les trace.

        Renvoie un dictionnaire {numéro d'image : champs} (aussi dans self.champs).
        """
        if not self._complet(self.dossier_entree):
            raise FileNotFoundError(f"X3d.txt, Y3d.txt, Z3d.txt introuvables dans {self.dossier_entree} : "
                                    "lancer d'abord la reconstruction 3D.")
        self.charger()
        nb = len(self.X)
        numeros = list(dict.fromkeys(range(nb)[n] for n in self.images))   # sans doublon, dans l'ordre
        print(f"{nb} images dans {self.dossier_entree} ; traitées : {numeros}"
              + ("  (Z inversé)" if self.z_inverse else "")
              + (f" ; déplacements / image {range(nb)[self.reference_deplacement]}"
                 if self.reference_deplacement else ""))
        self.grille = self.construire_grille()
        self._r_ref = (None, None)
        range(nb)[self.reference_deplacement]       # IndexError si l'image de référence n'existe pas
        if self.enregistrer_champs or self.enregistrer_figures:
            self.dossier_sortie.mkdir(parents=True, exist_ok=True)

        self.champs = {}
        for k, num in enumerate(numeros):
            print(f"Déformations : image {num} ({k + 1} / {len(numeros)})", end="\r")
            champs = self.calculer(num)
            self.champs[num] = champs
            if self.enregistrer_champs:
                np.savez_compressed(self.dossier_sortie / f"champs_{num}.npz",
                                    Xgrille=self.grille["X"], Ygrille=self.grille["Y"], **champs)
        print()
        if self.enregistrer_champs:
            print(f"Champs enregistrés dans {self.dossier_sortie} (champs_<n>.npz)")

        if self.enregistrer_figures or self.afficher_figures:
            for num in numeros:
                if self.nuage_3d:
                    self.tracer_nuage(num)
                for g in self.grandeurs:
                    self.tracer(num, g)

        if self.carte_k3_k2:                      # en dernier, après tous les autres tracés
            self.carte = self.calculer_carte_k3_k2()
            self.tracer_carte_k3_k2()
        if self.profils:
            self.resultats_profils = self.calculer_profils()
            self.tracer_profils()
        return self.champs

    def charger(self):
        """Lit X3d, Y3d, Z3d ; change le signe de Z si demandé (ou si auto et que le dôme descend).

        Changer le signe de Z (symétrie z -> -z) ne modifie ni J, ni I1, ni I2, ni E, C, H, ni les
        composantes xx, yy, zz, xy de F et LE : seuls Uz et les composantes xz, yz de F et LE
        changent de signe. Le choix sert à garder les mêmes conventions que les figures de la
        reconstruction (dôme vers le haut, Uz > 0).
        """
        self.X, self.Y, self.Z = (np.loadtxt(self.dossier_entree / f, ndmin=2) for f in self.FICHIERS)
        if self.exclusions_manuelles:
            from Pycaso.retouche_class import ExclusionsTaches
            n = ExclusionsTaches(self.dossier_essai, self.source).appliquer(self.X, self.Y, self.Z)
            if n:
                print(f"Exclusions manuelles : {n} tache(s) retirée(s)")
        inverse = self.inverser_z
        if inverse is None:
            dz = self.Z - self.Z[0]
            inverse = bool(np.nanmax(-dz) > np.nanmax(dz))
        if inverse:
            self.Z = -self.Z
        self.z_inverse = inverse
        return self.X, self.Y, self.Z

    

    # ----- grille -----

    def construire_grille(self):
        """Grille régulière sur la zone initiale ; la ligne 0 est en haut (Y max), comme une image."""
        x0, y0 = self.X[0], self.Y[0]
        ok = np.isfinite(x0) & np.isfinite(y0) & np.isfinite(self.Z[0])
        x0, y0 = x0[ok], y0[ok]
        xmin, xmax, ymin, ymax = x0.min(), x0.max(), y0.min(), y0.max()
        n = self.taille_grille
        Xg, Yg = np.meshgrid(np.linspace(xmin, xmax, n), np.linspace(ymax, ymin, n), indexing="xy")

        if self.masque == "disque":           # comme getdef.py : disque centré sur la grille
            xc, yc = Xg[n // 2, n // 2], Yg[n // 2, n // 2]
            rayon = self.rayon_masque * (xmax - xmin) / 2
            dedans = (Xg - xc) ** 2 + (Yg - yc) ** 2 <= rayon ** 2
        elif self.masque == "enveloppe":      # enveloppe convexe des taches initiales
            from scipy.spatial import Delaunay
            dedans = Delaunay(np.column_stack((x0, y0))).find_simplex(np.column_stack((Xg.ravel(), Yg.ravel())))
            dedans = (dedans >= 0).reshape(Xg.shape)
        else:
            dedans = np.ones_like(Xg, dtype=bool)
        return {"X": Xg, "Y": Yg, "dedans": dedans,
                "dx": Xg[0, 1] - Xg[0, 0], "dy": Yg[1, 0] - Yg[0, 0],   # dy < 0 (Y décroît vers le bas)
                "etendue": (xmin, xmax, ymin, ymax)}

    def interpoler(self, num):
        """Positions x, y, z de l'image num, fonctions de la position initiale, sur la grille."""
        g = self.grille
        x0, y0 = self.X[0], self.Y[0]
        val = (self.X[num], self.Y[num], self.Z[num])
        ok = np.isfinite(x0) & np.isfinite(y0) & np.isfinite(self.Z[0])
        for v in val:
            ok &= np.isfinite(v)          # taches perdues sur l'image num : écartées
        sortie = []
        for v in val:
            if self.interpolation == "rbf":
                f = Rbf(x0[ok], y0[ok], v[ok], function=self.fonction_rbf, smooth=self.lissage)
                sortie.append(f(g["X"], g["Y"]))
            elif self.interpolation == "rbf_polynome":
                f = RBFInterpolator(np.column_stack((x0[ok], y0[ok])), v[ok], kernel=self.fonction_rbf,
                                    degree=1, smoothing=self.lissage, neighbors=self.voisins or None)
                sortie.append(f(np.column_stack((g["X"].ravel(), g["Y"].ravel()))).reshape(g["X"].shape))
            else:
                sortie.append(griddata((x0[ok], y0[ok]), v[ok], (g["X"], g["Y"]), method="linear"))
        return np.stack(sortie, axis=-1)          # (n, n, 3)

    # ----- calcul -----

    @staticmethod
    def _log_sym(A):
        """Logarithme d'une matrice symétrique définie positive (sur les deux derniers axes)."""
        w, V = np.linalg.eigh(A)
        w = np.log(np.clip(w, 1e-12, None))
        return np.einsum("...ik,...k,...jk->...ij", V, w, V)

    def calculer(self, num):
        """Tous les champs de l'image num, sur la grille (NaN hors du masque)."""
        g = self.grille
        r = self.interpoler(num)              # positions actuelles r(X, Y)
        ref = range(len(self.X))[self.reference_deplacement]
        if getattr(self, "_r_ref", (None,))[0] != ref:          # positions de référence, calculées une fois
            self._r_ref = (ref, r if num == ref else self.interpoler(ref))
        r0 = self._r_ref[1]

        # F1 : dérivées de r par rapport à X (colonnes) et Y (lignes)
        drdX = np.gradient(r, g["dx"], axis=1)
        drdY = np.gradient(r, g["dy"], axis=0)
        F1 = np.stack((drdX, drdY), axis=-1)             # (n, n, 3, 2)

        # normale et rapport de surfaces : |drdX ^ drdY| = sqrt(det(F1ᵀF1)) = det U1
        normale = np.cross(drdX, drdY)
        J = np.linalg.norm(normale, axis=-1)
        with np.errstate(invalid="ignore", divide="ignore"):
            F2 = normale / J[..., None] ** 2              # n / J, avec n unitaire
        F = np.concatenate((F1, F2[..., None]), axis=-1)  # (n, n, 3, 3)

        invalide = ~g["dedans"] | ~np.isfinite(F).all(axis=(-2, -1)) | ~(J > 0)
        I = np.eye(3)
        F[invalide] = I                       # valeur neutre pour les calculs, remise à NaN ensuite

        Ft = np.swapaxes(F, -1, -2)
        C = Ft @ F
        H = 0.5 * self._log_sym(C)
        # invariants de la partie déviatorique de H
        dev = H - (np.trace(H, axis1=-2, axis2=-1) / 3)[..., None, None] * I
        K2 = np.sqrt(np.sum(dev * dev, axis=(-2, -1)))
        with np.errstate(invalid="ignore", divide="ignore"):
            K3 = 3 * np.sqrt(6) * np.linalg.det(dev) / K2 ** 3
        champs = {
            "U": r - r0,
            "F": F,
            "C": C,
            "E": 0.5 * (C - I),
            "H": H,
            "LE": 0.5 * self._log_sym(F @ Ft),
            "J": J,
            "I1": np.trace(C, axis1=-2, axis2=-1),
            "I2": 0.5 * (np.trace(C, axis1=-2, axis2=-1) ** 2
                         - np.trace(C @ C, axis1=-2, axis2=-1)),
            "K2": K2,
            "K3": K3,
        }
        if self.epaisseur_initiale is not None:
            # incompressibilité : λ1 λ2 λ3 = 1 et J = λ1 λ2, donc h / h0 = λ3 = 1 / J
            champs["h"] = self.epaisseur_initiale / J
        for v in champs.values():
            v[invalide] = np.nan
        champs["masque"] = ~invalide
        return champs

    # ----- cartographie K3 = f(K2) -----

    def images_carte_resolues(self):
        """Numéros d'images de l'intervalle carte_images (première, dernière incluse, pas)."""
        nb = len(self.X)
        debut, fin, pas = self.carte_images
        debut, fin = range(nb)[debut], range(nb)[fin]          # IndexError si hors limites ; -1 = dernière
        if debut > fin:
            raise ValueError(f"carte_images : première image ({debut}) après la dernière ({fin})")
        return list(range(debut, fin + 1, pas))

    @staticmethod
    def _k2_k3(H):
        """K2 et K3 de la partie déviatorique de H (deux derniers axes) ; K3 est borné à [-1, 1]
        (écarts d'arrondi) et vaut NaN là où K2 ≈ 0 (sollicitation indéfinie)."""
        dev = H - (np.trace(H, axis1=-2, axis2=-1) / 3)[..., None, None] * np.eye(3)
        K2 = np.sqrt(np.sum(dev * dev, axis=(-2, -1)))
        with np.errstate(invalid="ignore", divide="ignore"):
            K3 = np.clip(3 * np.sqrt(6) * np.linalg.det(dev) / K2 ** 3, -1, 1)
        K3[~(K2 > 1e-12)] = np.nan
        return K2, K3

    def _zones(self, champs):
        """K2 et K3 de chaque mini-zone (carré de taille_zone x taille_zone points de grille).

        H est moyenné sur les points valides de la zone, puis K2 et K3 sont calculés sur ce H moyen ;
        les zones dont moins de la moitié des points sont dans le masque valent NaN. Les points
        de grille en trop sur les bords (n non multiple de taille_zone) sont ignorés.
        """
        s = self.taille_zone
        ok = champs["masque"]
        nzy, nzx = ok.shape[0] // s, ok.shape[1] // s
        if nzy < 1 or nzx < 1:
            raise ValueError(f"taille_zone ({s}) plus grande que la grille {ok.shape}")
        my, mx = nzy * s, nzx * s
        H = np.where(ok[..., None, None], champs["H"], 0.0)[:my, :mx]
        Hz = H.reshape(nzy, s, nzx, s, 3, 3).sum(axis=(1, 3))
        valides = ok[:my, :mx].reshape(nzy, s, nzx, s).sum(axis=(1, 3))
        with np.errstate(invalid="ignore", divide="ignore"):
            Hz = Hz / valides[..., None, None]
        Hz[valides < 0.5 * s * s] = np.nan
        return self._k2_k3(Hz)

    def calculer_carte_k3_k2(self):
        """K2 et K3 de chaque mini-zone pour chaque image de l'intervalle, puis histogramme 2D.

        Les images déjà calculées (self.champs) sont réutilisées, les autres sont calculées
        à la volée (sans être conservées). Renvoie un dictionnaire (None si aucun couple valide) :
            images         numéros d'images
            K2, K3         tableaux (images, zones_y, zones_x), NaN hors masque
            bords_k2/k3    bords des cases de l'histogramme
            frequence      (bins_k2, bins_k3) : nombre de couples / nombre total de couples valides
            nb_couples     nombre de couples (K2 > 0, K3 défini) sur toutes les images et toutes les zones
        """
        images = self.images_carte_resolues()
        k2s, k3s = [], []
        for i, num in enumerate(images):
            print(f"Cartographie K3(K2) : image {num} ({i + 1} / {len(images)})", end="\r")
            champs = self.champs[num] if num in self.champs else self.calculer(num)
            k2, k3 = self._zones(champs)
            k2s.append(k2)
            k3s.append(k3)
        print()
        k2, k3 = np.stack(k2s), np.stack(k3s)
        valide = np.isfinite(k2) & np.isfinite(k3) & (k2 > 0)
        if not valide.any():
            print("Cartographie K3(K2) : aucune mini-zone avec K2 > 0 (image 0 seule ? déformation nulle ?)")
            return None
        k2_max = float(k2[valide].max())
        bords_k2 = np.linspace(0, k2_max, self.bins_k2 + 1)
        bords_k3 = np.linspace(-1, 1, self.bins_k3 + 1)
        comptes, _, _ = np.histogram2d(k2[valide], k3[valide], bins=(bords_k2, bords_k3))
        return {"images": np.array(images), "K2": k2, "K3": k3,
                "bords_k2": bords_k2, "bords_k3": bords_k3,
                "frequence": comptes / valide.sum(), "nb_couples": int(valide.sum())}

    def tracer_carte_k3_k2(self):
        """Carte de la fréquence des couples (K2, K3) : K2 > 0 en abscisse, -1 ≤ K3 ≤ 1 en ordonnée,
        couleur = fréquence en échelle logarithmique (cases vides en blanc)."""
        c = self.carte
        if c is None:
            return
        nb = len(self.X)
        if self.enregistrer_champs:
            np.savez_compressed(self.dossier_sortie / "carte_K3_K2.npz", **c)
            print(f"Cartographie K3(K2) enregistrée dans {self.dossier_sortie} (carte_K3_K2.npz)")
        if not (self.enregistrer_figures or self.afficher_figures):
            return
        freq = np.ma.masked_equal(c["frequence"], 0)
        if freq.count() == 0:                       # tout hors de [0, inf]
            print("Cartographie K3(K2) : aucun couple dans l'intervalle de K2 demandé, rien à tracer")
            return
        cmap = plt.get_cmap(self.colormap).copy()
        cmap.set_bad("white")
        fig, ax = plt.subplots(figsize=(8, 6), layout="constrained")
        im = ax.pcolormesh(c["bords_k2"], c["bords_k3"], freq.T, cmap=cmap,
                           norm=LogNorm(vmin=freq.min(), vmax=freq.max()))
        ax.set_xlim(c["bords_k2"][0], c["bords_k2"][-1])
        ax.set_ylim(-1, 1)
        ax.set_xlabel("K2")
        ax.set_ylabel("K3")
        ax.grid(alpha=0.3)
        fig.colorbar(im, ax=ax, label="Fréquence (échelle log)")
        images = c["images"]
        ax.set_title(f"K3 = f(K2) - {self.source}\nimages {images[0]} à {images[-1]}, "
                     f"{c['nb_couples']} couples")
        self._finir_figure(fig, f"Carte_K3_K2_{images[0]}a{images[-1]}-{nb}.svg")

    # ----- profils radiaux -----

    @classmethod
    def composantes_profil(cls, grandeur):
        """Composantes proposées pour le profil d'une grandeur ("" pour un scalaire)."""
        nature = cls.GRANDEURS[grandeur][1]
        if nature == "tenseur":
            sym = grandeur not in cls.TENSEURS_NON_SYMETRIQUES
            return tuple(c for c in cls.COMPOSANTES if not (sym and c in cls.NON_SYMETRIQUES)) \
                + cls.COMPOSANTES_POLAIRES
        if nature == "vecteur":
            return cls.COMPOSANTES_VECTEUR
        return ("",)

    @staticmethod
    def indice_centre(X0, Y0, Z0):
        """Tache (colonne de X3d) la plus proche du centre de la zone initiale (même choix que PressionUz)."""
        ok = np.isfinite(X0) & np.isfinite(Y0) & np.isfinite(Z0)
        if not ok.any():
            raise ValueError("Aucune tache valide à l'image 0")
        xc, yc = (X0[ok].min() + X0[ok].max()) / 2, (Y0[ok].min() + Y0[ok].max()) / 2
        dist = np.hypot(X0 - xc, Y0 - yc)
        dist[~ok] = np.inf
        return int(np.argmin(dist))

    @staticmethod
    def nom_courbe(grandeur, composante):
        return f"{grandeur} {composante}".strip() if composante not in ("x", "y", "z") else f"{grandeur}{composante}"

    def _valeurs_profil(self, champs, grandeur, composante, cos, sin):
        """Champ scalaire (n, n) d'une grandeur et d'une composante (cartésienne ou polaire)."""
        v = champs[grandeur]
        nature = self.GRANDEURS[grandeur][1]
        if nature == "scalaire":
            return v
        if nature == "vecteur":
            if composante == "norme":
                return np.linalg.norm(v, axis=-1)
            if composante == "radiale":
                return v[..., 0] * cos + v[..., 1] * sin
            return v[..., "xyz".index(composante)]
        if composante in self.COMPOSANTES:
            i, j = self.COMPOSANTES[composante]
            return v[..., i, j]
        # composantes polaires : base (e_r, e_θ, e_z) au point, tenseur Q T Qᵀ
        er = np.stack((cos, sin, np.zeros_like(cos)), axis=-1)
        et = np.stack((-sin, cos, np.zeros_like(cos)), axis=-1)
        a, b = {"rr": (er, er), "θθ": (et, et), "rθ": (er, et)}[composante]
        return np.einsum("...i,...ij,...j->...", a, v, b)

    def calculer_profils(self):
        """Moyenne de chaque courbe sur des anneaux autour de l'axe, en fonction du rayon initial.

        Renvoie un dictionnaire : centre (x0, y0), indice_centre, r (milieu des anneaux), bords,
        rayon_max et courbes : liste de dict (grandeur, composante, image, moyenne, ecart_type,
        min, max, nb) sur les anneaux.
        """
        g = self.grille
        nb = len(self.X)
        j = self.indice_centre(self.X[0], self.Y[0], self.Z[0]) if self.point_axe is None else self.point_axe
        if not (0 <= j < self.X.shape[1]) or not np.isfinite([self.X[0, j], self.Y[0, j]]).all():
            raise ValueError(f"Tache du centre {j} absente de l'image 0")
        xc, yc = self.X[0, j], self.Y[0, j]
        dx, dy = g["X"] - xc, g["Y"] - yc
        r = np.hypot(dx, dy)
        with np.errstate(invalid="ignore", divide="ignore"):
            cos, sin = np.where(r > 0, dx / r, 1.0), np.where(r > 0, dy / r, 0.0)
        rayon_max = float(r[g["dedans"]].max())
        bords = np.linspace(0, rayon_max, self.profil_anneaux + 1)
        bords_phi = np.linspace(0, 90.0, self.profil_anneaux + 1)
        anneau_r = np.clip(np.digitize(r, bords) - 1, 0, self.profil_anneaux - 1)
        if any(p[4] == "angle" for p in self.profils):   # repère du plan initial : normale = « verticale »
            Rp, P0 = self.repere_plan_initial()
            centre0 = (np.array([xc, yc, self.Z[0, j]]) - P0) @ Rp.T
        print(f"Profils radiaux : centre = tache {j}{' (automatique)' if self.point_axe is None else ''} "
              f"(x0 = {xc:.4g} mm, y0 = {yc:.4g} mm), rayon de l'échantillon {rayon_max:.4g} mm, "
              f"{self.profil_anneaux} anneaux (en r, ou en angle φ de 0 à 90°)")

        calcules = {}                              # champs des images hors de self.images, calculés une fois
        courbes = []
        for k, (grandeur, comp, image, graphe, abscisse) in enumerate(self.profils):
            num = range(nb)[image]
            print(f"Profils radiaux : courbe {k + 1} / {len(self.profils)}", end="\r")
            if num in self.champs:
                champs = self.champs[num]
            else:
                if num not in calcules:
                    calcules[num] = self.calculer(num)
                champs = calcules[num]
            v = self._valeurs_profil(champs, grandeur, comp, cos, sin)
            ok = np.isfinite(v) & g["dedans"]
            if abscisse == "angle":                # angle de chaque point sur le dôme à cette image
                phi = self.angle_depuis_centre(champs, Rp, P0, centre0)
                ok &= np.isfinite(phi)
                anneau = np.clip(np.digitize(phi, bords_phi) - 1, 0, self.profil_anneaux - 1)
            else:
                anneau = anneau_r
            stats = {cle: np.full(self.profil_anneaux, np.nan) for cle in ("moyenne", "ecart_type", "min", "max")}
            nb_pts = np.zeros(self.profil_anneaux, dtype=int)
            for a in range(self.profil_anneaux):
                vals = v[ok & (anneau == a)]
                nb_pts[a] = vals.size
                if vals.size:
                    stats["moyenne"][a], stats["ecart_type"][a] = vals.mean(), vals.std()
                    stats["min"][a], stats["max"][a] = vals.min(), vals.max()
            b_ = bords_phi if abscisse == "angle" else bords
            courbes.append(dict(grandeur=grandeur, composante=comp, image=num, nb=nb_pts, abscisse=abscisse,
                                x=(b_[:-1] + b_[1:]) / 2,
                                graphe=graphe if graphe is not None else f"{grandeur} {comp} ({abscisse})", **stats))
        print()
        return {"centre": np.array([xc, yc]), "indice_centre": j, "r": (bords[:-1] + bords[1:]) / 2,
                "phi": (bords_phi[:-1] + bords_phi[1:]) / 2, "bords": bords, "bords_phi": bords_phi,
                "rayon_max": rayon_max, "courbes": courbes}

    def repere_plan_initial(self):
        """(R, P0) : rotation et origine telles que q = R (p − P0) ait z' normal au plan moyen des taches de
        l'image 0 (état plat pour une source corrigée), orienté vers le dôme."""
        x0, y0, z0 = self.X[0], self.Y[0], self.Z[0]
        ok = np.isfinite(x0) & np.isfinite(y0) & np.isfinite(z0)
        P0 = np.array([x0[ok].mean(), y0[ok].mean(), z0[ok].mean()])
        A = np.column_stack((np.ones(ok.sum()), x0[ok] - P0[0], y0[ok] - P0[1]))
        _, b, c = np.linalg.lstsq(A, z0[ok] - P0[2], rcond=None)[0]
        n = np.array([-b, -c, 1.0]) / np.sqrt(1 + b * b + c * c)     # z inversé si besoin : dôme vers z > 0
        ez = np.array([0.0, 0.0, 1.0])
        v, cos = np.cross(n, ez), float(n @ ez)
        Vx = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
        return np.eye(3) + Vx + Vx @ Vx / (1 + cos), P0             # rotation de n vers ez (Rodrigues)

    def angle_depuis_centre(self, champs, Rp, P0, centre0):
        """φ (°) de chaque nœud : angle entre la verticale et la droite (point central du plan initial ->
        position actuelle du nœud) ; 0 au pôle, 90° dans le plan initial. NaN hors du masque."""
        pos = champs["U"] + self._r_ref[1]                         # positions actuelles (U = r − r(référence))
        q = (pos - P0) @ Rp.T - centre0
        rho = np.hypot(q[..., 0], q[..., 1])
        phi = np.degrees(np.arctan2(rho, q[..., 2]))
        return np.where(champs["masque"], np.clip(phi, 0, 90), np.nan)  # sous le plan (bruit au mors) : 90°

    def tracer_profils(self):
        """Une fenêtre par numéro de graphe (ou, sans numéro, par grandeur et composante) ; une courbe par
        (grandeur, composante, image) : moyenne sur l'anneau et plage d'incertitude (écart-type ou min-max).
        Dans une fenêtre, une même grandeur garde sa couleur ; chaque image a son style de trait et son
        marqueur. Toutes les fenêtres s'ouvrent ensemble."""
        res = self.resultats_profils
        nb = len(self.X)
        r = res["r"]
        if self.enregistrer_champs or self.enregistrer_figures:
            self.dossier_sortie.mkdir(parents=True, exist_ok=True)
        if self.enregistrer_champs:              # tableau : r puis, pour chaque courbe, moyenne, écart-type, min, max, nb
            colonnes, entete = [r, res["phi"]], ["r_mm", "angle_deg"]     # abscisse de chaque courbe : _r ou _angle
            for c in res["courbes"]:
                nom = (f"{self.nom_courbe(c['grandeur'], c['composante'])}_image{c['image']}"
                       f"_{'angle' if c['abscisse'] == 'angle' else 'r'}").replace(" ", "_")
                for cle in ("moyenne", "ecart_type", "min", "max", "nb"):
                    colonnes.append(c[cle])
                    entete.append(f"{nom}_{cle}")
            np.savetxt(self.dossier_sortie / "profils_radiaux.csv", np.column_stack(colonnes), delimiter=",",
                       header=",".join(entete), comments="", fmt="%.6g")
            print(f"Profils radiaux enregistrés dans {self.dossier_sortie} (profils_radiaux.csv)")
        if not (self.enregistrer_figures or self.afficher_figures):
            return

        groupes = {}                                     # graphe -> courbes, dans l'ordre
        for c in res["courbes"]:
            groupes.setdefault(c["graphe"], []).append(c)
        couleurs = plt.rcParams["axes.prop_cycle"].by_key()["color"]
        styles = ("-", "--", ":", "-.", (0, (5, 1, 1, 1, 1, 1)), (0, (8, 3)))
        marqueurs = ("o", "s", "^", "D", "v", "P")
        plage = {"ecart-type": "moyenne ± écart-type selon θ", "min-max": "moyenne, min et max selon θ",
                 "aucune": "moyenne selon θ"}[self.profil_incertitude]
        figures = []
        for k_graphe, (graphe, courbes) in enumerate(groupes.items(), start=1):
            fig, ax = plt.subplots(figsize=(10, 6), layout="constrained")
            noms = list(dict.fromkeys(self.nom_courbe(c["grandeur"], c["composante"]) for c in courbes))
            vus = {}                                     # grandeur -> nombre d'images déjà tracées
            for c in courbes:
                nom = self.nom_courbe(c["grandeur"], c["composante"])
                coul = couleurs[noms.index(nom) % len(couleurs)]
                k = vus.get(nom, 0)
                vus[nom] = k + 1
                etiquette = f"image {c['image']}" if len(noms) == 1 else f"{nom} - image {c['image']}"
                ax.plot(c["x"], c["moyenne"], linestyle=styles[k % len(styles)], marker=marqueurs[k % len(marqueurs)],
                        ms=4, mfc="none" if k else coul, color=coul, label=etiquette)
                if self.profil_incertitude == "ecart-type":
                    bas, haut = c["moyenne"] - c["ecart_type"], c["moyenne"] + c["ecart_type"]
                elif self.profil_incertitude == "min-max":
                    bas, haut = c["min"], c["max"]
                else:
                    continue
                ax.fill_between(c["x"], bas, haut, color=coul, alpha=0.15, lw=0)
            if len(noms) == 1:                           # une seule grandeur : son titre complet
                c = courbes[0]
                titre = self.GRANDEURS[c["grandeur"]][0] + (f" - composante {c['composante']}"
                                                             if c["composante"] else "")
            else:
                titre = ", ".join(noms)
            numero = graphe if isinstance(graphe, int) else k_graphe
            ax.set_ylabel(" , ".join(noms))
            if courbes[0]["abscisse"] == "angle":
                ax.set_xlabel("φ (°), angle depuis la verticale, vu du point central du plan initial "
                              "(dôme reconstruit à chaque image)")
                ax.set_xlim(0, 90)
            else:
                ax.set_xlabel("r (mm), rayon dans la configuration initiale")
                ax.set_xlim(0, res["rayon_max"])
            ax.grid(alpha=0.3)
            ax.legend(fontsize=9, loc="best")
            ax.set_title(f"Graphe {numero} : {titre}\n{self.source} - {plage} - centre : tache "
                         f"{res['indice_centre']}", fontsize=11)
            try:
                fig.canvas.manager.set_window_title(f"Profils radiaux - graphe {numero}")
            except AttributeError:
                pass
            if self.enregistrer_figures:
                fig.savefig(chemin_libre(self.dossier_sortie / f"Profils_radiaux_graphe{numero}-{nb}.svg"))
            figures.append(fig)
        if self.afficher_figures:
            plt.show()                                   # toutes les fenêtres en même temps
        for fig in figures:
            plt.close(fig)

    # ----- figures -----

    def _finir_figure(self, fig, nom):
        if self.enregistrer_figures:
            fig.savefig(chemin_libre(self.dossier_sortie / nom))
        if self.afficher_figures:
            plt.show()
        plt.close(fig)

    def tracer(self, num, grandeur):
        """Cartographie(s) d'une grandeur pour l'image num : une vignette par composante,
        au plus VIGNETTES_PAR_LIGNE par ligne."""
        nb = len(self.X)
        champ = self.champs[num][grandeur]
        titre, nature = self.GRANDEURS[grandeur]
        if nature == "tenseur":
            sym = grandeur not in self.TENSEURS_NON_SYMETRIQUES      # yx, zx, zy = xy, xz, yz
            vignettes = [(f"{grandeur} {c}", champ[..., i, j])
                         for c, (i, j) in self.COMPOSANTES.items()
                         if c in self.composantes and not (sym and c in self.NON_SYMETRIQUES)]
        elif nature == "vecteur":
            vignettes = [(f"{grandeur}{c}", champ[..., k]) for k, c in enumerate("xyz")]
        else:
            vignettes = [(grandeur, champ)]
        if not vignettes:
            return

        # échelle de couleur unique pour toutes les vignettes de la page (comparables entre elles)
        toutes = np.concatenate([np.ravel(carte) for _, carte in vignettes])
        toutes = toutes[np.isfinite(toutes)]
        vmin, vmax = (toutes.min(), toutes.max()) if toutes.size else (None, None)

        nb_col = min(len(vignettes), self.VIGNETTES_PAR_LIGNE)
        nb_lig = -(-len(vignettes) // nb_col)                  # division arrondie au-dessus
        fig, axes = plt.subplots(nb_lig, nb_col, figsize=(5.5 * nb_col + 1, 5.5 * nb_lig),
                                 squeeze=False, layout="constrained")
        axes = axes.ravel()
        for ax, (nom, carte) in zip(axes, vignettes):
            im = ax.imshow(carte, extent=self.grille["etendue"], origin="upper", cmap=self.colormap,
                           vmin=vmin, vmax=vmax)
            ax.set_title(nom)
            ax.set_xlabel("X (mm)"); ax.set_ylabel("Y (mm)")
            ax.set_aspect("equal")
        fig.colorbar(im, ax=list(axes[:len(vignettes)]), shrink=0.8)     # une seule barre pour la page
        for ax in axes[len(vignettes):]:                       # cases vides de la dernière ligne
            ax.set_visible(False)
        fig.suptitle(f"{titre} - {self.source} - image {num} / {nb - 1}")
        self._finir_figure(fig, f"{grandeur}_{num}-{nb}.svg")

    def tracer_nuage(self, num):
        """Nuage 3D des taches de l'image num, couleur = z (ou déplacement z)."""
        nb = len(self.X)
        x, y, z = self.X[num], self.Y[num], self.Z[num]
        if self.nuage_deplacement:
            z = z - self.Z[range(nb)[self.reference_deplacement]]
        ok = np.isfinite(x) & np.isfinite(y) & np.isfinite(z)
        fig = plt.figure(figsize=(16, 9))
        ax = plt.axes(projection="3d")
        ax.grid(visible=True, color="grey", linestyle="-.", linewidth=0.3, alpha=0.2)
        sctt = ax.scatter3D(x[ok], y[ok], z[ok], alpha=0.8, c=z[ok], cmap=self.colormap)
        ax.set_xlabel("x (mm)", fontweight="bold")
        ax.set_ylabel("y (mm)", fontweight="bold")
        ax.set_zlabel("z (mm)", fontweight="bold")
        quoi = (f"déplacement z / image {range(nb)[self.reference_deplacement]}"
                if self.nuage_deplacement else "z")
        plt.title(f"{self.source} - image {num} / {nb - 1} - {quoi} (mm)"
                  + (" - Z inversé" if self.z_inverse else ""))
        fig.colorbar(sctt, ax=ax, shrink=0.5, aspect=5)
        self._finir_figure(fig, f"Nuage3D_{num}-{nb}.svg")