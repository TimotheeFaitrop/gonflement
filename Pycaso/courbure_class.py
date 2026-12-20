"""Courbures méridienne et circonférentielle du dôme, et contraintes de membrane qui en découlent.

Pour chaque image traitée, la surface du dôme r(X, Y) (positions actuelles des taches en fonction de
leur position à l'image 0) est lissée sur la grille de la classe Deformation :
    local         (conseillé) en chaque nœud, ajustement aux moindres carrés pondérés d'une surface du second
                  degré r(X, Y) sur les taches voisines (à moins de rayon_local mm, poids gaussien) : les dérivées
                  r_X, r_Y, r_XX, r_XY, r_YY sont les coefficients de l'ajustement. La courbure est donc lissée
                  sur environ rayon_local, sans forme imposée à l'ensemble du dôme : une asymétrie ou un défaut
                  local restent visibles ;
    revolution    surface de révolution autour d'un axe libre (position et inclinaison ajustées à chaque image),
                  profil méridien r(ψ) en coordonnées polaires autour d'un point de l'axe (convient jusqu'au
                  bord vertical d'un dôme hémisphérique). Iso-courbures : cercles dans les plans perpendiculaires
                  à l'axe, donc ni concentriques ni centrés vus de la caméra si l'axe est incliné. La console
                  donne l'écart RMS des taches au modèle et sa part « elliptique » (2 fois par tour : anisotropie) ;
    axisymetrique profil de révolution z'(ρ) = Σ a_k ρ^(2k) (k ≤ degre/2) ajusté sur toutes les taches dans le
                  repère du mors, autour d'un axe optimisé : κm = −z''/(1+z'²)^(3/2), κc = −z'/(ρ (1+z'²)^(1/2)).
                  Cartes concentriques par construction (une moyenne sur le tour) ; l'écart RMS des taches au
                  profil (console) dit si le dôme est vraiment de révolution ;
    polynome      ajustement aux moindres carrés d'un polynôme de degré total `degre` (base de Legendre)
                  sur x, y et z : surface lisse, dérivées exactes (conseillé : la courbure est une dérivée
                  seconde, très sensible au bruit des taches) ;
    rbf_polynome  interpolation de la classe Deformation (lissage conseillé), dérivées par différences finies ;
    rbf           idem (comme getdef.py).

En chaque point, avec n la normale (vers l'extérieur du dôme) et les formes fondamentales
(E, F, G) = (r_X·r_X, r_X·r_Y, r_Y·r_Y), (L, M, N) = (r_XX·n, r_XY·n, r_YY·n), la courbure normale dans
la direction tangente t = a r_X + b r_Y vaut
    κ(t) = − (L a² + 2 M a b + N b²) / (E a² + 2 F a b + G b²)        (> 0 pour un dôme gonflé)
    κm   direction méridienne : projection sur le plan tangent de la direction radiale (depuis l'axe du dôme,
         dans le repère du mors : plan des taches de l'image 0, inclinaison de la reconstruction retirée)
         axe : centre="axe" (par défaut) : axe de la surface de révolution ajustée sur les taches à chaque
         image (méthode revolution), les directions méridiennes sont perpendiculaires à cet axe ;
         centre="sommet" : sommet du dôme à chaque image, point où la surface est
         horizontale dans le repère du mors, trouvé entre les nœuds par ajustement d'un paraboloïde autour du
         point le plus haut ; centre="tache" : une tache choisie sur la photo (point_axe), ou à défaut la plus
         proche du centre de la zone initiale (comme PressionUz). Un axe décalé du sommet donne des cartes en
         « 8 » ; si κ1 ≠ κ2 au sommet (dôme non axisymétrique), le « 8 » est réel.
    κc   direction circonférentielle : n ∧ (direction méridienne)
Sur l'axe (direction radiale indéfinie), κm = κc = courbure moyenne. Courbures en 1/m.

Contraintes de membrane (équilibre d'une membrane axisymétrique gonflée, p = pression relative) :
    σm = p / (2 h κc)
    σc = p / (2 h κc) · (2 − κm / κc)
avec h = h0 / J l'épaisseur actuelle (incompressibilité, J = rapport de surfaces / image 0). Sans h0, les
tensions de membrane Tm = σm h et Tc = σc h (N/m) sont calculées à la place.

La pression de chaque image est celle du capteur au temps de l'image (comme PressionUz : data_ali.txt,
temps lu dans le nom des images de video_extenso_left).

Seules les taches de la partie libre de la membrane servent à la surface (le pli au bord du mors fausserait
tout) : celles du disque du masque, moins l'anneau serré dans le mors, repéré automatiquement (taches qui ne
bougent pas à la dernière image traitée).

Numérotation des images : lignes de X3d, comme Deformation (0 = image de référence des déformations :
état plat pour une source corrigée ; -1 = dernière).

Fichiers :
    <essai>/reconstruction/<source>/   X3d, Y3d, Z3d (entrée)
    <essai>/courbure/<source>/         courbure_<n>.npz, courbure_axe.txt et figures (sortie)
"""
import time
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import Normalize
from numpy.polynomial import legendre as leg

from Pycaso.deformation_class import Deformation
from Pycaso.pression_class import PressionUz
from Pycaso.reconstruction_class import Detect3D
from Pycaso.fichiers import chemin_libre


class Courbure:
    """Cartes de courbure (κm, κc) et de contraintes (σm, σc) d'un essai, pour les images choisies."""

    SOUS_DOSSIER_SORTIE = "courbure"
    METHODES = ("local", "revolution", "axisymetrique", "polynome", "rbf_polynome", "rbf")
    CENTRES = ("axe", "sommet", "tache")
    # facteur vers le pascal
    UNITES_PRESSION = {"Pa": 1.0, "hPa": 100.0, "kPa": 1e3, "MPa": 1e6, "mbar": 100.0, "bar": 1e5,
                       "psi": 6894.757, "mmHg": 133.322}

    def __init__(self,
                 # --- Essai ---
                 dossier_essai=None,        # ex. ../../Expériences/2026_10_29/essai1 ; None = <aujourd'hui>/essai1
                 source=None,               # reconstruction (Lpform_4, Lpform_4_corrige...) ; None = la première
                 # --- Surface ---
                 taille_grille=100,         # points de la grille par côté (grille de Deformation)
                 methode="local",           # "local" (conseillé), "polynome", "rbf_polynome" ou "rbf"
                 rayon_local=5.0,           # local : rayon (mm, config. initiale) des taches prises autour de
                                            # chaque nœud ; plus grand = moins de bruit, courbure plus lissée
                 degre=6,                   # polynome : degré total du polynôme
                 fonction_rbf=None,         # rbf : fonction de base radiale ; None = celle par défaut
                 lissage=0.0,               # rbf : lissage (0 = passe par les taches : courbure très bruitée)
                 masque="disque",           # "disque", "enveloppe" ou "aucun" (voir Deformation)
                 rayon_masque=0.9,          # × demi-largeur de la zone initiale (zone tracée ; l'anneau du mors
                                            # est en plus retiré automatiquement de l'ajustement)
                 centre="axe",              # axe du dôme : "axe" (axe de révolution ajusté), "sommet" ou "tache"
                 point_axe=None,            # centre="tache" : tache de l'axe (colonne de X3d, voir choisir_point) ;
                                            # None = la plus proche du centre de la zone initiale
                 inverser_z=None,           # None = auto (dôme vers le haut) ; voir Deformation
                 exclusions_manuelles=True, # retirer les taches exclues à la main (retouche_gui)
                 # --- Contraintes ---
                 contraintes=True,          # calculer σm, σc (ou Tm, Tc sans h0) : demande la pression
                 epaisseur_initiale=None,   # h0 (mm) à l'image 0 ; None = tensions de membrane (N/m)
                 fichier_pression="data_ali.txt",
                 colonne_temps=0,
                 colonne_pression=1,
                 separateur=",",
                 lignes_entete=1,
                 pression_relative=True,    # pression − première mesure du capteur
                 unite_pression="mbar",     # clé de UNITES_PRESSION
                 decalage_temps=0.0,        # (s) temps capteur = temps image + décalage
                 interpolation_pression="lineaire",   # "lineaire" ou "proche"
                 # --- Images et figures ---
                 images=(-1,),              # lignes de X3d traitées (-1 = dernière)
                 nb_isolignes=12,           # lignes iso-valeur par carte
                 pas_maillage=3,            # maillage déformé tracé en gris : une ligne de grille sur pas_maillage
                 colormap="jet",
                 enregistrer_champs=True,   # courbure_<n>.npz
                 enregistrer_figures=True,  # figures .svg
                 afficher_figures=True):
        if methode not in self.METHODES:
            raise ValueError(f"methode inconnue : {methode} (choix : {', '.join(self.METHODES)})")
        if centre not in self.CENTRES:
            raise ValueError(f"centre inconnu : {centre} (choix : {', '.join(self.CENTRES)})")
        if not float(rayon_local) > 0:
            raise ValueError("rayon_local : rayon > 0 attendu (mm)")
        if int(degre) < 2:
            raise ValueError("degre : au moins 2 (la courbure est une dérivée seconde)")
        if contraintes and unite_pression not in self.UNITES_PRESSION:
            raise ValueError(f"unite_pression inconnue : {unite_pression} "
                             f"(choix : {', '.join(self.UNITES_PRESSION)})")
        if epaisseur_initiale is not None and not float(epaisseur_initiale) > 0:
            raise ValueError("epaisseur_initiale : épaisseur h0 > 0 attendue (mm)")
        if int(nb_isolignes) < 2 or int(pas_maillage) < 1:
            raise ValueError("nb_isolignes ≥ 2 et pas_maillage ≥ 1")
        try:
            plt.get_cmap(colormap)
        except ValueError:
            raise ValueError(f"colormap inconnue : {colormap!r}") from None
        self.dossier_essai = dossier_essai or Detect3D.chemin_par_defaut(time.strftime("%Y_%m_%d"))
        if source is None:
            dispo = Deformation(dossier_essai=self.dossier_essai, source="-").sources_disponibles()
            source = dispo[0] if dispo else Deformation.SOURCE_DEFAUT
        self.source = source
        self.taille_grille = int(taille_grille)
        self.methode = methode
        self.degre = int(degre)
        self.rayon_local = float(rayon_local)
        self.fonction_rbf = fonction_rbf
        self.lissage = float(lissage)
        self.masque = masque
        self.rayon_masque = float(rayon_masque)
        self.centre = centre
        self.point_axe = None if point_axe is None else int(point_axe)
        self.inverser_z = inverser_z
        self.exclusions_manuelles = exclusions_manuelles
        self.contraintes = bool(contraintes)
        self.epaisseur_initiale = None if epaisseur_initiale is None else float(epaisseur_initiale)
        self.fichier_pression = fichier_pression
        self.colonne_temps = int(colonne_temps)
        self.colonne_pression = int(colonne_pression)
        self.separateur = separateur
        self.lignes_entete = int(lignes_entete)
        self.pression_relative = pression_relative
        self.unite_pression = unite_pression
        self.decalage_temps = float(decalage_temps)
        self.interpolation_pression = interpolation_pression
        self.images = tuple(images)
        self.nb_isolignes = int(nb_isolignes)
        self.pas_maillage = int(pas_maillage)
        self.colormap = colormap
        self.enregistrer_champs = enregistrer_champs
        self.enregistrer_figures = enregistrer_figures
        self.afficher_figures = afficher_figures

    RESULTATS = ("deformation", "champs", "pressions", "axe", "grille", "indice_axe", "_repere", "_k_voisins",
                 "mors", "ajustements", "_rayon_effectif", "revolutions")

    def parametres(self):
        """Paramètres sous forme de dictionnaire (pour affichage)."""
        return {k: v for k, v in vars(self).items() if k not in self.RESULTATS}

    # ----- chemins et objets associés -----

    @property
    def dossier_sortie(self):
        """<essai>/courbure/<source>."""
        return Path(self.dossier_essai) / self.SOUS_DOSSIER_SORTIE / self.source

    def _deformation(self):
        """Deformation réglée comme ce calcul : chargement des taches, grille, masque, interpolation."""
        lisse = self.methode in ("polynome", "local", "axisymetrique", "revolution")   # surface lissée ici
        interp = "rbf_polynome" if lisse else self.methode
        return Deformation(dossier_essai=self.dossier_essai, source=self.source,
                           taille_grille=self.taille_grille, interpolation=interp,
                           fonction_rbf=None if lisse else self.fonction_rbf,
                           lissage=self.lissage, masque=self.masque, rayon_masque=self.rayon_masque,
                           inverser_z=self.inverser_z, exclusions_manuelles=self.exclusions_manuelles,
                           grandeurs=(), enregistrer_champs=False, enregistrer_figures=False,
                           afficher_figures=False)

    def _pression(self):
        """PressionUz réglé comme ce calcul (lecture du capteur, temps des images)."""
        return PressionUz(dossier_essai=self.dossier_essai, source=self.source,
                          fichier_pression=self.fichier_pression, colonne_temps=self.colonne_temps,
                          colonne_pression=self.colonne_pression, separateur=self.separateur,
                          lignes_entete=self.lignes_entete, pression_relative=self.pression_relative,
                          unite_pression=self.unite_pression, decalage_temps=self.decalage_temps,
                          interpolation=self.interpolation_pression, exclusions_manuelles=self.exclusions_manuelles,
                          enregistrer_resultats=False, enregistrer_figures=False, afficher_figures=False)

    # ----- point d'entrée -----

    def lancer(self):
        """Calcule courbures (et contraintes) des images demandées, les enregistre et les trace.

        Renvoie un dictionnaire {numéro d'image : champs} (aussi dans self.champs).
        """
        self.deformation = d = self._deformation()
        if not d._complet(d.dossier_entree):
            raise FileNotFoundError(f"X3d.txt, Y3d.txt, Z3d.txt introuvables dans {d.dossier_entree} : "
                                    "lancer d'abord la reconstruction 3D.")
        d.charger()
        nb = len(d.X)
        numeros = list(dict.fromkeys(range(nb)[n] for n in self.images))
        d.grille = self.grille = d.construire_grille()
        self._repere = self.repere_mors(d)                # avant de retirer l'anneau du mors
        self._restreindre_taches(d, numeros)
        self._k_voisins = self._nombre_voisins(d)
        self.ajustements, self.revolutions = {}, {}
        self.indice_axe = None
        if self.centre == "tache":
            j = PressionUz.indice_centre(d) if self.point_axe is None else self.point_axe
            if not (0 <= j < d.X.shape[1]) or not np.isfinite([d.X[0, j], d.Y[0, j]]).all():
                raise ValueError(f"Tache de l'axe {j} absente de l'image 0")
            self.indice_axe = j
            print(f"Axe du dôme : tache {j}{' (automatique)' if self.point_axe is None else ''}, "
                  f"x0 = {d.X[0, j]:.4g} mm, y0 = {d.Y[0, j]:.4g} mm")

        self.pressions = None
        if self.contraintes:
            p = self._pression()
            if not p.chemin_pression.is_file():
                raise FileNotFoundError(f"Fichier de pression introuvable : {p.chemin_pression}")
            lp = p.pression_lignes(nb)
            self.pressions = lp["pression"]
            print(f"Pression ({self.unite_pression}) aux images traitées : "
                  + ", ".join(f"{n} : {self.pressions[n]:.4g}" for n in numeros))
            if not np.isfinite(self.pressions[numeros]).all():
                print("⚠ pression inconnue (hors de la plage du capteur) pour certaines images : contraintes NaN")

        print(f"{nb} images dans {d.dossier_entree} ; traitées : {numeros}"
              + ("  (Z inversé)" if d.z_inverse else "")
              + f" ; surface : {self.methode}"
              + (f" de degré {self.degre}" if self.methode in ("polynome", "axisymetrique", "revolution") else "")
              + (f", rayon {self.rayon_local:g} mm (~{self._k_voisins} taches par nœud)"
                 if self.methode == "local" else ""))
        if self.enregistrer_champs or self.enregistrer_figures:
            self.dossier_sortie.mkdir(parents=True, exist_ok=True)

        self.champs, self.axe = {}, []
        for k, num in enumerate(numeros):
            print(f"Courbures : image {num} ({k + 1} / {len(numeros)})", end="\r")
            c = self.calculer(num)
            self.champs[num] = c
            self.axe.append(self._valeurs_axe(num, c))
            if self.enregistrer_champs:
                np.savez_compressed(self.dossier_sortie / f"courbure_{num}.npz",
                                    Xgrille=self.grille["X"], Ygrille=self.grille["Y"], **c)
        print()
        for num, aj in self.ajustements.items():   # axisymétrique : écart des taches au profil de révolution
            print(f"Image {num} : profil de révolution sur {aj['nb_taches']} taches, hauteur {aj['hauteur']:.4g} mm, "
                  f"écart RMS des taches {1e3 * aj['rms']:.3g} µm ({100 * aj['rms'] / max(aj['hauteur'], 1e-12):.2g} % "
                  "de la hauteur ; au-delà de quelques %, le dôme n'est pas de révolution : cartes = moyenne sur le tour)")
        n0 = self._repere[0][2]                       # normale du plan de l'image 0 (repère de la reconstruction)
        for num, rv in self.revolutions.items():
            h = max(rv["hauteur"], 1e-12)
            print(f"Image {num} : surface de révolution sur {rv['nb_taches']} taches, axe incliné de "
                  f"{np.degrees(np.arccos(min(1.0, abs(rv['t'] @ n0)))):.1f}° / normale de l'état plat ; écart RMS "
                  f"{1e3 * rv['rms']:.3g} µm ({100 * rv['rms'] / h:.2g} % de la hauteur), dont elliptique (2 fois par tour, "
                  f"anisotropie) {1e3 * rv['ellipse']:.3g} µm")
        for num, c in self.champs.items():
            print(f"Image {num} : axe ({self.centre}) en x = {c['centre'][0]:.4g} mm, y = {c['centre'][1]:.4g} mm"
                  + (f" ; décalé de {float(c['decalage_axe']):.3g} mm du nœud de grille le plus haut"
                     if "decalage_axe" in c else ""))
        for ligne in self.axe:                    # κ1 ≠ κ2 sur l'axe : dôme non axisymétrique, cartes en « 8 »
            k1, k2 = ligne[2 + self.COLONNES_AXE.index("kappa_1")], ligne[2 + self.COLONNES_AXE.index("kappa_2")]
            if np.isfinite(k1) and np.isfinite(k2) and k1 + k2 > 0:
                ecart = 200 * (k1 - k2) / (k1 + k2)
                alerte = " : dôme non axisymétrique, cartes en « 8 » près de l'axe" if ecart > 2 else ""
                print(f"Image {ligne[0]} : sur l'axe, courbures principales {k1:.4g} et {k2:.4g} 1/m "
                      f"(écart {ecart:.1f} %{alerte})")
        self._enregistrer_axe()
        if self.enregistrer_figures or self.afficher_figures:
            for num in numeros:
                self.tracer(num)
        return self.champs

    # ----- surface -----

    def _base(self, X, Y):
        """Coordonnées réduites dans [-1, 1] de la zone initiale (pour la base de Legendre)."""
        xmin, xmax, ymin, ymax = self.grille["etendue"]
        cx, cy = (xmin + xmax) / 2, (ymin + ymax) / 2
        s = max(xmax - xmin, ymax - ymin) / 2
        return (X - cx) / s, (Y - cy) / s, s

    def surface(self, num):
        """Positions r et dérivées r_X, r_Y, r_XX, r_XY, r_YY sur la grille, chacune (n, n, 3)."""
        d, g = self.deformation, self.grille
        if self.methode == "local":
            return self.surface_locale(num)
        if self.methode != "polynome":
            r = d.interpoler(num)
            rX = np.gradient(r, g["dx"], axis=1)
            rY = np.gradient(r, g["dy"], axis=0)
            return (r, rX, rY, np.gradient(rX, g["dx"], axis=1), np.gradient(rX, g["dy"], axis=0),
                    np.gradient(rY, g["dy"], axis=0))

        x0, y0 = d.X[0], d.Y[0]
        val = np.column_stack((d.X[num], d.Y[num], d.Z[num]))
        ok = np.isfinite(x0) & np.isfinite(y0) & np.isfinite(d.Z[0]) & np.isfinite(val).all(axis=1)
        u, v, s = self._base(x0[ok], y0[ok])
        deg = self.degre
        i, j = np.meshgrid(np.arange(deg + 1), np.arange(deg + 1), indexing="ij")
        garde = (i + j <= deg).ravel()                    # degré total ≤ deg
        if ok.sum() < 2 * garde.sum():
            raise ValueError(f"Image {num} : {ok.sum()} taches pour {garde.sum()} coefficients "
                             f"(degré {deg}) : baisser le degré")
        A = leg.legvander2d(u, v, [deg, deg])[:, garde]
        coef, *_ = np.linalg.lstsq(A, val[ok], rcond=None)
        C = np.zeros(((deg + 1) ** 2, 3))
        C[garde] = coef
        C = C.reshape(deg + 1, deg + 1, 3)                # C[i, j] : coefficient de P_i(u) P_j(v)

        U, V, _ = self._base(g["X"], g["Y"])

        def valeur(c, du=0, dv=0):
            if du:
                c = leg.legder(c, du, axis=0)
            if dv:
                c = leg.legder(c, dv, axis=1)
            return np.stack([leg.legval2d(U, V, c[..., k]) for k in range(3)], axis=-1) / s ** (du + dv)

        return (valeur(C), valeur(C, 1), valeur(C, 0, 1), valeur(C, 2), valeur(C, 1, 1), valeur(C, 0, 2))

    # ----- zone d'ajustement (partie libre de la membrane) -----

    @staticmethod
    def repere_mors(d):
        """(R, P0) : q = R (p − P0) a z' normal au plan moyen des taches de l'image 0 (plan du mors), vers le dôme."""
        x0, y0, z0 = d.X[0], d.Y[0], d.Z[0]
        ok = np.isfinite(x0) & np.isfinite(y0) & np.isfinite(z0)
        P0 = np.array([x0[ok].mean(), y0[ok].mean(), z0[ok].mean()])
        A = np.column_stack((np.ones(ok.sum()), x0[ok] - P0[0], y0[ok] - P0[1]))
        _, b, c = np.linalg.lstsq(A, z0[ok] - P0[2], rcond=None)[0]
        n = np.array([-b, -c, 1.0]) / np.sqrt(1 + b * b + c * c)
        v, cos = np.cross(n, [0.0, 0.0, 1.0]), float(n[2])
        Vx = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
        return np.eye(3) + Vx + Vx @ Vx / (1 + cos), P0           # rotation de n vers z (Rodrigues)

    def zone_ajustement(self, x0, y0):
        """Taches (positions initiales) utilisées pour la surface : celles du disque du masque (toutes sinon).

        Le bord du mors est un pli (pente discontinue entre le dôme et l'anneau serré resté plat) : une surface
        ajustée à travers ce pli ondule (cartes en taches, κm très négatif au bord, courbure fausse sur l'axe).
        """
        g = self.grille
        if self.masque != "disque":
            return np.isfinite(x0) & np.isfinite(y0)
        n = g["X"].shape[0]
        xc, yc = g["X"][n // 2, n // 2], g["Y"][n // 2, n // 2]
        xmin, xmax, _, _ = g["etendue"]
        with np.errstate(invalid="ignore"):
            return np.hypot(x0 - xc, y0 - yc) <= self.rayon_masque * (xmax - xmin) / 2

    def _restreindre_taches(self, d, numeros):
        """Retire (NaN) les taches hors de la zone d'ajustement : hors du disque du masque, et l'anneau serré
        dans le mors, repéré automatiquement.

        Mors : à la dernière image traitée, les taches qui ont bougé de moins de 5 % du déplacement maximal
        sont serrées. Centre du mors = centre des taches qui bougent ; rayon du mors = distance à ce centre
        des premières taches immobiles. Seules les taches à moins de 95 % de ce rayon sont gardées.
        """
        x0, y0 = d.X[0], d.Y[0]
        valides = np.isfinite(x0) & np.isfinite(y0) & np.isfinite(d.Z[0])
        dedans = self.zone_ajustement(x0, y0)
        self.mors = None
        dz = np.abs(d.Z[max(numeros)] - d.Z[0])
        ref_dz = np.nanpercentile(dz[valides], 98) if np.isfinite(dz[valides]).any() else 0.0   # sans les aberrants
        if ref_dz > 0:
            seuil = 0.05 * ref_dz
            mobile = valides & np.isfinite(dz) & (dz >= seuil)
            immobile = valides & np.isfinite(dz) & (dz < seuil)
            if mobile.sum() >= 10 and immobile.sum() >= 5:
                cx, cy = x0[mobile].mean(), y0[mobile].mean()
                rho = np.hypot(x0 - cx, y0 - cy)
                rayon_mors = float(np.nanpercentile(rho[immobile], 2))
                garde = dedans & valides & (rho < 0.95 * rayon_mors)
                if rayon_mors > 0.5 * np.nanmax(rho[valides]) and garde.sum() >= max(30, 0.3 * valides.sum()):
                    self.mors = (cx, cy, rayon_mors)            # anneau immobile bien en périphérie
                    dedans = garde
                    print(f"Mors repéré : centre x0 = {cx:.4g} mm, y0 = {cy:.4g} mm, rayon libre ≈ {rayon_mors:.4g} mm "
                          f"(taches à moins de {0.95 * rayon_mors:.4g} mm gardées)")
        if self.mors is None:
            print("Mors non repéré (pas d'anneau de taches immobiles en périphérie) : seul le masque limite la zone")
        print(f"Zone d'ajustement : {int((dedans & valides).sum())} / {int(valides.sum())} taches")
        for A in (d.X, d.Y, d.Z):
            A[:, ~dedans] = np.nan

    # ----- surface locale -----

    def _nombre_voisins(self, d):
        """Nombre de taches voisines demandées par nœud : ~1,5 × celles attendues à moins de rayon_local."""
        x0, y0 = d.X[0], d.Y[0]
        ok = np.isfinite(x0) & np.isfinite(y0) & np.isfinite(d.Z[0])
        n = int(ok.sum())
        if n < 6:
            raise ValueError(f"{n} taches dans la zone d'ajustement : impossible d'ajuster une surface")
        aire = np.pi * (max(np.ptp(x0[ok]), np.ptp(y0[ok])) / 2) ** 2
        k = int(np.ceil(1.5 * n / aire * np.pi * self.rayon_local ** 2))
        k = int(np.clip(max(k, 2 * self.MIN_VOISINS), 10, min(n, 600)))
        attendu = n / aire * np.pi * self.rayon_local ** 2
        if self.methode == "local" and attendu < self.MIN_VOISINS:
            r_eff = self.rayon_local * np.sqrt(self.MIN_VOISINS / max(attendu, 1e-9))
            print(f"⚠ environ {attendu:.0f} taches à moins de {self.rayon_local:g} mm d'un nœud : le rayon est agrandi "
                  f"là où il le faut (≈ {r_eff:.3g} mm) pour avoir au moins {self.MIN_VOISINS} taches")
        return k

    MIN_VOISINS = 15                   # taches au moins dans chaque ajustement local (6 inconnues)

    def surface_locale(self, num):
        """Positions et dérivées par ajustement local, en chaque nœud du masque.

        Autour du nœud (X_n, Y_n), x, y et z des taches voisines sont ajustés par
            r ≈ r_n + r_X dX + r_Y dY + ½ r_XX dX² + r_XY dX dY + ½ r_YY dY²
        (moindres carrés, poids exp(−(d / (h / 2))²), nul au-delà de h). h = rayon_local, agrandi pour un nœud
        qui a moins de MIN_VOISINS taches à cette distance (mouchetis peu dense).
        """
        from scipy.spatial import cKDTree
        d, g = self.deformation, self.grille
        x0, y0 = d.X[0], d.Y[0]
        P = np.column_stack((d.X[num], d.Y[num], d.Z[num]))
        ok = np.isfinite(x0) & np.isfinite(y0) & np.isfinite(d.Z[0]) & np.isfinite(P).all(axis=1)
        M, P = np.column_stack((x0[ok], y0[ok])), P[ok]
        noeuds = g["dedans"].copy()
        if getattr(self, "mors", None) is not None:         # pas de nœud au-delà des taches gardées (extrapolation)
            cx, cy, rm = self.mors
            noeuds &= np.hypot(g["X"] - cx, g["Y"] - cy) < 0.95 * rm
        Xn, Yn = g["X"][noeuds], g["Y"][noeuds]
        k = min(self._k_voisins, len(M))
        dist, idx = cKDTree(M).query(np.column_stack((Xn, Yn)), k=k)
        kmin = min(self.MIN_VOISINS, k) - 1
        h = np.maximum(self.rayon_local, dist[:, kmin])[:, None]   # rayon par nœud (mm)
        u, v = (M[idx, 0] - Xn[:, None]) / h, (M[idx, 1] - Yn[:, None]) / h
        w = np.where(dist <= h, np.exp(-(dist / (h / 2)) ** 2), 0.0)
        assez = (w > 0).sum(axis=1) >= 8                          # 6 inconnues : au moins 8 taches
        A = np.stack((np.ones_like(u), u, v, u * u / 2, u * v, v * v / 2), axis=-1)
        sw = np.sqrt(w)[..., None]
        Aw, bw = A * sw, P[idx] * sw
        ATA = np.einsum("nki,nkj->nij", Aw, Aw)
        ATb = np.einsum("nki,nkc->nic", Aw, bw)
        ATA[~assez] = np.eye(6)
        ATb[~assez] = 0.0
        ATA += 1e-12 * np.trace(ATA, axis1=1, axis2=2)[:, None, None] * np.eye(6)
        coef = np.linalg.solve(ATA, ATb)                          # (nœuds, 6, 3)
        coef[~assez] = np.nan
        sortie = []
        for i, f in enumerate((np.ones_like(h), h, h, h * h, h * h, h * h)):
            champ = np.full(g["X"].shape + (3,), np.nan)
            champ[noeuds] = coef[:, i] / f
            sortie.append(champ)
        self._rayon_effectif = float(np.median(h))
        return tuple(sortie)                                      # r, r_X, r_Y, r_XX, r_XY, r_YY

    # ----- sommet du dôme -----

    def sommet(self, q, dedans, iterations=8):
        """Sommet du dôme dans le repère du mors : point où la surface est horizontale, entre les nœuds.

        Départ au nœud le plus haut, puis paraboloïde z' = a + b u + c v + d u² + e u v + f v² ajusté sur les
        nœuds à moins de rayon (2 × rayon_local, au moins 3 pas de grille) et déplacement à son sommet,
        jusqu'à convergence. Renvoie ((x', y') du sommet, nœud le plus proche, décalage / nœud le plus haut).
        """
        g = self.grille
        z = np.where(dedans, q[..., 2], -np.inf)
        i0, j0 = np.unravel_index(np.argmax(z), z.shape)
        x, y = q[i0, j0, 0], q[i0, j0, 1]
        rayon = max(2 * self.rayon_local, 3 * abs(g["dx"]))
        for _ in range(iterations):
            sel = dedans & (np.hypot(q[..., 0] - x, q[..., 1] - y) <= rayon)
            if sel.sum() < 12:
                break
            uu, vv, zz = q[sel, 0] - x, q[sel, 1] - y, q[sel, 2]
            A = np.column_stack((np.ones_like(uu), uu, vv, uu * uu, uu * vv, vv * vv))
            _, b, c, dd, e, f = np.linalg.lstsq(A, zz, rcond=None)[0]
            H = np.array([[2 * dd, e], [e, 2 * f]])
            if not np.all(np.linalg.eigvalsh(H) < 0):            # pas de maximum (dôme presque plat)
                break
            pas = np.linalg.solve(H, [-b, -c])
            pas *= min(1.0, rayon / max(np.hypot(*pas), 1e-12))  # pas plus loin que la zone ajustée
            x, y = x + pas[0], y + pas[1]
            if np.hypot(*pas) < 1e-3 * abs(g["dx"]):
                break
        dist = np.where(dedans, np.hypot(q[..., 0] - x, q[..., 1] - y), np.inf)
        ic, jc = np.unravel_index(np.argmin(dist), dist.shape)
        return (x, y), (ic, jc), float(np.hypot(x - q[i0, j0, 0], y - q[i0, j0, 1]))

    # ----- calcul -----

    def calculer(self, num):
        """Champs de l'image num sur la grille (NaN hors du masque) : positions, courbures (1/m),
        rapport de surfaces J et, si demandé, épaisseur h (mm), tensions (N/m) et contraintes (MPa)."""
        if self.methode == "axisymetrique":
            return self._calculer_axisymetrique(num)
        if self.methode == "revolution":
            return self._calculer_revolution(num)
        g = self.grille
        r, rX, rY, rXX, rXY, rYY = self.surface(num)
        normale = np.cross(rX, rY)
        J = np.linalg.norm(normale, axis=-1)
        with np.errstate(invalid="ignore", divide="ignore"):
            n = normale / J[..., None]
        if np.nanmean(n[..., 2]) < 0:                     # normale vers l'extérieur du dôme (z > 0)
            n = -n
        point = lambda a, b: np.sum(a * b, axis=-1)
        E, F, G = point(rX, rX), point(rX, rY), point(rY, rY)
        L, M, N = point(rXX, n), point(rXY, n), point(rYY, n)
        det = E * G - F ** 2
        with np.errstate(invalid="ignore", divide="ignore"):
            moyenne = -(E * N - 2 * F * M + G * L) / (2 * det)       # courbure moyenne (1/mm)
            gauss = (L * N - M ** 2) / det                            # courbure de Gauss (1/mm²)
            ecart = np.sqrt(np.clip(moyenne ** 2 - gauss, 0, None))
        k1, k2 = moyenne + ecart, moyenne - ecart

        # axe du dôme et directions méridienne / circonférentielle, dans le repère du mors (sans inclinaison)
        dedans = g["dedans"] & np.isfinite(r).all(axis=-1) & (J > 0) & np.isfinite(det) & (det > 0)
        R, P0 = self._repere
        q = (r - P0) @ R.T                                # q[..., 2] : hauteur au-dessus du plan du mors
        decalage = None
        if self.centre == "axe":                          # axe de révolution ajusté : radial ⟂ à l'axe
            rv = self.revolution(num)
            w = r - rv["O"]
            radial = w - (w @ rv["t"])[..., None] * rv["t"]
            rho = np.linalg.norm(radial, axis=-1)
            sommet3d = rv["O"] + rv["a"][0] * rv["t"]
            dist = np.where(dedans, np.linalg.norm(r - sommet3d, axis=-1), np.inf)
            ic, jc = np.unravel_index(np.argmin(dist), dist.shape)
            xc, yc = sommet3d[:2]
        elif self.centre == "sommet":
            (xq, yq), (ic, jc), decalage = self.sommet(q, dedans)
        else:                                             # nœud le plus proche de la position initiale de la tache
            d, j = self.deformation, self.indice_axe
            ic, jc = np.unravel_index(np.argmin(np.hypot(g["X"] - d.X[0, j], g["Y"] - d.Y[0, j])), g["X"].shape)
            xq, yq = q[ic, jc, 0], q[ic, jc, 1]
        if self.centre != "axe":
            radial_q = np.stack((q[..., 0] - xq, q[..., 1] - yq, np.zeros_like(J)), axis=-1)
            rho = np.linalg.norm(radial_q, axis=-1)
            radial = radial_q @ R                         # retour au repère de la reconstruction
            zc = q[ic, jc, 2] if np.isfinite(q[ic, jc, 2]) else 0.0
            xc, yc = (R.T @ np.array([xq, yq, zc]) + P0)[:2]
        with np.errstate(invalid="ignore", divide="ignore"):
            tm = radial - point(radial, n)[..., None] * n
            tm /= np.linalg.norm(tm, axis=-1)[..., None]
        tc = np.cross(n, tm)

        def normale_dans(t):
            """Courbure normale (1/mm) dans la direction tangente t."""
            a_, b_ = point(t, rX), point(t, rY)
            with np.errstate(invalid="ignore", divide="ignore"):
                a = (G * a_ - F * b_) / det                # t = a r_X + b r_Y
                b = (E * b_ - F * a_) / det
                return -(L * a * a + 2 * M * a * b + N * b * b) / (E * a * a + 2 * F * a * b + G * b * b)

        km, kc = normale_dans(tm), normale_dans(tc)
        sur_axe = rho < 1.5 * abs(g["dx"])                 # direction radiale indéfinie : courbure moyenne
        km[sur_axe] = kc[sur_axe] = moyenne[sur_axe]

        champs = {"x": r[..., 0], "y": r[..., 1], "z": r[..., 2],
                  "kappa_m": 1e3 * km, "kappa_c": 1e3 * kc,               # 1/mm -> 1/m
                  "kappa_1": 1e3 * k1, "kappa_2": 1e3 * k2,
                  "courbure_moyenne": 1e3 * moyenne, "courbure_gauss": 1e6 * gauss, "J": J}
        return self._finir_champs(champs, num, J, dedans, (xc, yc), (ic, jc), decalage)

    def _finir_champs(self, champs, num, J, dedans, centre, indice, decalage=None):
        """Tensions / contraintes (si pression), NaN hors du masque, axe et pression."""
        if self.pressions is not None:
            p = self.pressions[num] * self.UNITES_PRESSION[self.unite_pression]       # Pa
            with np.errstate(invalid="ignore", divide="ignore"):
                kc_m = np.where(np.abs(champs["kappa_c"]) > 1e-9, champs["kappa_c"], np.nan)
                Tm = p / (2 * kc_m)                                                    # N/m
                Tc = Tm * (2 - champs["kappa_m"] / kc_m)
            champs.update(tension_m=Tm, tension_c=Tc)
            if self.epaisseur_initiale is not None:
                h = self.epaisseur_initiale / J                                        # mm
                champs.update(h=h, sigma_m=Tm / (h * 1e-3) / 1e6, sigma_c=Tc / (h * 1e-3) / 1e6)   # MPa
        for k, v in champs.items():
            if k not in ("x", "y", "z"):
                v[~dedans] = np.nan
        champs["masque"] = dedans
        champs["centre"] = np.array(centre, dtype=float)
        champs["indice_centre"] = np.array(indice)
        if decalage is not None:
            champs["decalage_axe"] = np.array(decalage)
        champs["pression"] = np.array(np.nan if self.pressions is None else self.pressions[num])
        return champs

    # ----- surface de révolution à axe libre (méthode revolution, centre="axe") -----

    @staticmethod
    def _base_axe(t):
        """Deux vecteurs unitaires perpendiculaires à t (et entre eux)."""
        a = np.cross(t, [1.0, 0, 0] if abs(t[0]) < 0.9 else [0, 1.0, 0])
        a /= np.linalg.norm(a)
        return a, np.cross(t, a)

    TAU_INCLINAISON = 15.0             # (°) échelle de pénalité de l'inclinaison de l'axe / normale de l'état plat

    def revolution(self, num):
        """Surface de révolution ajustée sur les taches de l'image num (calculée une fois par image).

        Axe : point O et direction t libres. Pour chaque tache, s = (p − O)·t, ρ = distance à l'axe,
        ψ = atan2(ρ, s) (0 au sommet), r = |p − O| ; profil méridien r(ψ) = Σ a_k ψ^(2k), k ≤ degre/2
        (pair : lisse au sommet ; polaire : accepte un bord vertical). Départ : axe le long de la normale de
        l'état plat, passant par le centre de la sphère ajustée sur les taches ; l'axe ne s'incline que si
        l'ajustement y gagne nettement (pénalité, au plus 30°).
        Renvoie un dict : O, t, a, rms (mm), ellipse (mm, part de l'écart qui revient 2 fois par tour),
        hauteur (mm, du sommet à la tache la plus basse le long de l'axe), nb_taches.
        """
        if num in self.revolutions:
            return self.revolutions[num]
        from scipy.optimize import least_squares
        d = self.deformation
        P = np.column_stack((d.X[num], d.Y[num], d.Z[num]))
        P = P[np.isfinite(P).all(axis=1)]
        nb_k = max(self.degre // 2, 1) + 1
        if len(P) < max(3 * nb_k, 12):
            raise ValueError(f"Image {num} : {len(P)} taches, trop peu pour une surface de révolution")
        A = np.column_stack((2 * P, np.ones(len(P))))       # sphère de départ
        c = np.linalg.lstsq(A, (P ** 2).sum(axis=1), rcond=None)[0]
        C, Rs = c[:3], np.sqrt(max(c[3] + c[:3] @ c[:3], 1e-12))
        t0 = self._repere[0][2]                         # normale du plan de l'état plat (vers le dôme)
        e1, e2 = self._base_axe(t0)

        def modele(p):
            O = C + p[0] * e1 + p[1] * e2 + p[2] * t0
            t = t0 + p[3] * e1 + p[4] * e2
            t = t / np.linalg.norm(t)
            w = P - O
            s_ = w @ t
            rho = np.linalg.norm(w - s_[:, None] * t, axis=1)
            psi = np.arctan2(rho, s_)
            M = (psi ** 2)[:, None] ** np.arange(nb_k)
            a = np.linalg.lstsq(M, np.hypot(rho, s_), rcond=None)[0]
            return O, t, a, w, M @ a - np.hypot(rho, s_)

        # 1) axe parallèle à la normale de l'état plat (sa position seule est ajustée)
        r1 = least_squares(lambda p: modele(np.r_[p, 0.0, 0.0])[4], np.zeros(3), x_scale=Rs / 10)
        sigma0 = max(float(np.sqrt(np.mean(r1.fun ** 2))), 1e-6)
        # 2) inclinaison libre, pénalisée au-delà d'environ TAU_INCLINAISON et bornée à ±30° : sur un dôme
        #    presque sphérique, l'axe est mal défini (toute droite passant par le centre convient) et reste vertical
        tau = np.tan(np.radians(self.TAU_INCLINAISON))
        poids = np.sqrt(len(P)) * sigma0 / tau
        borne = np.tan(np.radians(30))
        res = least_squares(lambda p: np.r_[modele(p)[4], poids * p[3:]],
                            np.r_[r1.x, 0.0, 0.0], x_scale=[Rs / 10] * 3 + [0.05] * 2,
                            bounds=([-np.inf] * 3 + [-borne] * 2, [np.inf] * 3 + [borne] * 2))
        O, t, a, w, ecart = modele(res.x)
        b1, b2 = self._base_axe(t)
        th = np.arctan2(w @ b2, w @ b1)
        H = np.column_stack((np.ones_like(th), np.cos(2 * th), np.sin(2 * th)))
        h2 = np.linalg.lstsq(H, ecart, rcond=None)[0]
        rv = {"O": O, "t": t, "a": a, "rms": float(np.sqrt(np.mean(ecart ** 2))), "ellipse": float(np.hypot(*h2[1:])),
              "hauteur": float(a[0] - np.min(w @ t)), "nb_taches": len(P)}
        self.revolutions[num] = rv
        return rv

    def _calculer_revolution(self, num):
        """Courbures de la surface de révolution à axe libre, aux nœuds (positions : ajustement local)."""
        g = self.grille
        rv = self.revolution(num)
        O, t, a = rv["O"], rv["t"], rv["a"]
        r, rX, rY, *_ = self.surface_locale(num)
        w = r - O
        s_ = w @ t
        rho = np.linalg.norm(w - s_[..., None] * t, axis=-1)
        psi = np.arctan2(rho, s_)
        k = np.arange(len(a))
        p2 = psi ** 2
        R_ = sum(a[i] * p2 ** i for i in k)                               # r(ψ)
        Rp_sur_psi = sum(2 * i * a[i] * p2 ** (i - 1) for i in k[1:])    # r'(ψ)/ψ
        Rpp = sum(2 * i * (2 * i - 1) * a[i] * p2 ** (i - 1) for i in k[1:])
        Rp = Rp_sur_psi * psi
        sinc = np.sinc(psi / np.pi)                                       # sin ψ / ψ
        with np.errstate(invalid="ignore", divide="ignore"):
            norme = np.sqrt(R_ ** 2 + Rp ** 2)
            km = (R_ ** 2 + 2 * Rp ** 2 - R_ * Rpp) / norme ** 3          # courbure de la méridienne (1/mm)
            kc = (R_ * sinc - Rp_sur_psi * np.cos(psi)) / (norme * R_ * sinc)   # = n_ρ / ρ
        J = np.linalg.norm(np.cross(rX, rY), axis=-1)
        dedans = g["dedans"] & np.isfinite(r).all(axis=-1) & (J > 0)
        sommet = O + a[0] * t
        ic, jc = np.unravel_index(np.argmin(np.where(dedans, np.linalg.norm(r - sommet, axis=-1), np.inf)), J.shape)
        champs = {"x": r[..., 0], "y": r[..., 1], "z": r[..., 2],
                  "kappa_m": 1e3 * km, "kappa_c": 1e3 * kc,
                  "kappa_1": 1e3 * np.maximum(km, kc), "kappa_2": 1e3 * np.minimum(km, kc),
                  "courbure_moyenne": 1e3 * (km + kc) / 2, "courbure_gauss": 1e6 * km * kc, "J": J,
                  "psi": np.degrees(psi)}
        return self._finir_champs(champs, num, J, dedans, sommet[:2], (ic, jc))

    # ----- profil de révolution (méthode axisymetrique) -----

    def ajuster_axisymetrique(self, num):
        """Ajuste z'(ρ) = Σ a_k (ρ/s)^(2k), k = 0..degre//2, autour d'un axe (x', y') optimisé (repère du mors).

        Renvoie un dict : a, s, centre (x', y'), rms (mm, écart des taches au profil), hauteur (mm), nb_taches.
        """
        from scipy.optimize import least_squares
        d = self.deformation
        R, P0 = self._repere
        P = np.column_stack((d.X[num], d.Y[num], d.Z[num]))
        ok = np.isfinite(P).all(axis=1)
        nb_k = max(self.degre // 2, 1) + 1
        if ok.sum() < 3 * nb_k:
            raise ValueError(f"Image {num} : {ok.sum()} taches pour un profil de degré {self.degre}")
        x, y, z = ((P[ok] - P0) @ R.T).T
        s = float(np.max(np.hypot(x - x.mean(), y - y.mean())))
        A = np.column_stack((np.ones_like(x), x, y, x * x + y * y))      # départ : paraboloïde de révolution
        _, b, c, e = np.linalg.lstsq(A, z, rcond=None)[0]
        c0 = np.array([-b / (2 * e), -c / (2 * e)]) if abs(e) > 1e-12 else np.array([x.mean(), y.mean()])
        if not np.all(np.isfinite(c0)) or np.hypot(*(c0 - [x.mean(), y.mean()])) > s:
            c0 = np.array([x.mean(), y.mean()])

        def profil(centre):
            u2 = ((x - centre[0]) ** 2 + (y - centre[1]) ** 2) / s ** 2
            M = u2[:, None] ** np.arange(nb_k)
            a = np.linalg.lstsq(M, z, rcond=None)[0]
            return a, M @ a - z

        res = least_squares(lambda cc: profil(cc)[1], c0, x_scale=s / 10)
        a, residu = profil(res.x)
        return {"a": a, "s": s, "centre": res.x, "rms": float(np.sqrt(np.mean(residu ** 2))),
                "hauteur": float(a[0] - a.sum()), "nb_taches": int(ok.sum())}

    def _calculer_axisymetrique(self, num):
        """Courbures d'une surface de révolution z'(ρ) ajustée sur les taches : cartes concentriques."""
        g = self.grille
        R, P0 = self._repere
        aj = self.ajuster_axisymetrique(num)
        self.ajustements[num] = aj
        a, s, (xq, yq) = aj["a"], aj["s"], aj["centre"]
        kk = np.arange(len(a))
        r, rX, rY, *_ = self.surface_locale(num)                 # positions des nœuds et J (ajustement local)
        q = (r - P0) @ R.T
        rho = np.hypot(q[..., 0] - xq, q[..., 1] - yq)
        u2 = (rho / s) ** 2
        fp_sur_rho = sum(2 * k * a[k] * u2 ** (k - 1) for k in kk[1:]) / s ** 2       # séries paires : pas de
        fpp = sum(2 * k * (2 * k - 1) * a[k] * u2 ** (k - 1) for k in kk[1:]) / s ** 2  # singularité sur l'axe
        fp = fp_sur_rho * rho
        km = -fpp / (1 + fp ** 2) ** 1.5                          # 1/mm, > 0 pour un dôme vers le haut
        kc = -fp_sur_rho / np.sqrt(1 + fp ** 2)
        J = np.linalg.norm(np.cross(rX, rY), axis=-1)
        dedans = g["dedans"] & np.isfinite(r).all(axis=-1) & (J > 0)
        ic, jc = np.unravel_index(np.argmin(np.where(dedans, rho, np.inf)), rho.shape)
        xc, yc = (R.T @ np.array([xq, yq, a[0]]) + P0)[:2]       # axe dans le repère de la reconstruction
        champs = {"x": r[..., 0], "y": r[..., 1], "z": r[..., 2],
                  "kappa_m": 1e3 * km, "kappa_c": 1e3 * kc,
                  "kappa_1": 1e3 * np.maximum(km, kc), "kappa_2": 1e3 * np.minimum(km, kc),
                  "courbure_moyenne": 1e3 * (km + kc) / 2, "courbure_gauss": 1e6 * km * kc, "J": J,
                  "residu_rms": np.full(J.shape, 1e3 * aj["rms"])}           # µm
        return self._finir_champs(champs, num, J, dedans, (xc, yc), (ic, jc))

    # ----- valeurs sur l'axe -----

    COLONNES_AXE = ("kappa_m", "kappa_c", "kappa_1", "kappa_2", "h", "tension_m", "tension_c", "sigma_m", "sigma_c")

    def _valeurs_axe(self, num, c):
        ic, jc = c["indice_centre"]
        return [num, float(c["pression"])] + [float(c[k][ic, jc]) if k in c else np.nan for k in self.COLONNES_AXE]

    def _enregistrer_axe(self):
        if not self.enregistrer_champs or not self.axe:
            return
        np.savetxt(chemin_libre(self.dossier_sortie / "courbure_axe.txt"), np.array(self.axe),
                   fmt=["%d"] + ["%.6g"] * (1 + len(self.COLONNES_AXE)),
                   header=f"valeurs sur l'axe du dôme ({self.centre}) : image pression_{self.unite_pression} "
                          "kappa_m_1/m kappa_c_1/m kappa_1_1/m kappa_2_1/m h_mm tension_m_N/m tension_c_N/m "
                          "sigma_m_MPa sigma_c_MPa\n"
                          "kappa_1, kappa_2 : courbures principales ; κ1 ≠ κ2 sur l'axe = dôme non axisymétrique "
                          "(cartes de κm, κc en « 8 » près de l'axe)")
        print(f"Champs enregistrés dans {self.dossier_sortie} (courbure_<n>.npz, courbure_axe.txt)")

    # ----- figures -----

    def _finir_figure(self, fig, nom):
        if self.enregistrer_figures:
            fig.savefig(chemin_libre(self.dossier_sortie / nom))
        if self.afficher_figures:
            plt.show()
        plt.close(fig)

    def _carte(self, fig, ax, c, champ, etiquette, lettre):
        """Maillage déformé en gris, lignes iso-valeur colorées et annotées, barre de couleur."""
        x, y, m = c["x"], c["y"], c["masque"]
        xs, ys = np.where(m, x, np.nan), np.where(m, y, np.nan)
        p = self.pas_maillage
        for k in range(0, x.shape[0], p):
            ax.plot(xs[k, :], ys[k, :], c="0.65", lw=0.5, zorder=1)
        for k in range(0, x.shape[1], p):
            ax.plot(xs[:, k], ys[:, k], c="0.65", lw=0.5, zorder=1)
        valeurs = champ[np.isfinite(champ)]
        if valeurs.size:
            vmin, vmax = float(valeurs.min()), float(valeurs.max())
            if vmax - vmin < 1e-12 * max(1.0, abs(vmax)):
                vmin, vmax = vmin - 0.5, vmax + 0.5
            norme = Normalize(vmin, vmax)
            niveaux = np.linspace(vmin, vmax, self.nb_isolignes + 2)[1:-1]
            cs = ax.contour(x, y, champ, levels=niveaux, cmap=self.colormap, norm=norme,
                            linewidths=1.0, zorder=2)
            ax.clabel(cs, fmt=lambda v: f"{v:.5g}", fontsize=7, colors="k")
            barre = fig.colorbar(plt.cm.ScalarMappable(norm=norme, cmap=self.colormap), ax=ax,
                                 fraction=0.046, pad=0.04)
            barre.ax.set_title(etiquette, fontsize=10, loc="left")
        ax.plot(*c["centre"], "k+", ms=14, mew=1.5, zorder=3)          # axe du dôme
        ax.set_aspect("equal")
        ax.set_xlabel("x (mm)")
        ax.set_ylabel("y (mm)")
        ax.text(0.98, 0.98, lettre, transform=ax.transAxes, ha="right", va="top", fontsize=12)

    def tracer(self, num):
        """Une figure par image, sur la configuration actuelle : courbures κm, κc en haut ;
        contraintes σm, σc (ou tensions Tm, Tc sans h0) en bas. + noir : axe du dôme."""
        c = self.champs[num]
        nb = len(self.deformation.X)
        p = float(c["pression"])
        texte_p = f" - p = {p:.4g} {self.unite_pression}" if np.isfinite(p) else ""
        lignes = [(("kappa_m", "κm (1/m)"), ("kappa_c", "κc (1/m)"))]
        if "sigma_m" in c:
            lignes.append((("sigma_m", "σm (MPa)"), ("sigma_c", "σc (MPa)")))
        elif "tension_m" in c:
            lignes.append((("tension_m", "Tm (N/m)"), ("tension_c", "Tc (N/m)")))
        fig, axes = plt.subplots(len(lignes), 2, figsize=(14, 6.2 * len(lignes)), squeeze=False,
                                 layout="constrained")
        lettres = iter("abcd")
        for ligne, cartes in zip(axes, lignes):
            for ax, (cle, etiquette) in zip(ligne, cartes):
                self._carte(fig, ax, c, c[cle], etiquette, f"({next(lettres)})")
        axe = ("axe du profil de révolution" if self.methode == "axisymetrique"
               else "axe de révolution ajusté" if self.methode == "revolution" or self.centre == "axe"
               else f"tache {self.indice_axe}" if self.centre == "tache" else "sommet ajusté")
        meth = (f"local, rayon {self.rayon_local:g} mm" if self.methode == "local"
                else f"profil de révolution de degré {self.degre}" if self.methode == "axisymetrique"
                else f"révolution à axe libre, degré {self.degre}" if self.methode == "revolution"
                else f"polynôme de degré {self.degre}" if self.methode == "polynome" else self.methode)
        fig.suptitle(f"{self.source} - image {num} / {nb - 1}{texte_p} - axe : {axe} (+) - surface : {meth}")
        self._finir_figure(fig, f"Courbures_contraintes_{num}-{nb}.svg")