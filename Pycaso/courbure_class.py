"""Courbures méridienne et circonférentielle du dôme, et contraintes de membrane qui en découlent.

Pour chaque image traitée, la surface du dôme r(X, Y) (positions actuelles des taches en fonction de
leur position à l'image 0) est lissée sur la grille de la classe Deformation :
    polynome      ajustement aux moindres carrés d'un polynôme de degré total `degre` (base de Legendre)
                  sur x, y et z : surface lisse, dérivées exactes (conseillé : la courbure est une dérivée
                  seconde, très sensible au bruit des taches) ;
    rbf_polynome  interpolation de la classe Deformation (lissage conseillé), dérivées par différences finies ;
    rbf           idem (comme getdef.py).

En chaque point, avec n la normale (vers l'extérieur du dôme) et les formes fondamentales
(E, F, G) = (r_X·r_X, r_X·r_Y, r_Y·r_Y), (L, M, N) = (r_XX·n, r_XY·n, r_YY·n), la courbure normale dans
la direction tangente t = a r_X + b r_Y vaut
    κ(t) = − (L a² + 2 M a b + N b²) / (E a² + 2 F a b + G b²)        (> 0 pour un dôme gonflé)
    κm   direction méridienne : projection sur le plan tangent de la direction radiale (depuis l'axe du dôme)
         axe : par défaut la tache la plus proche du centre de la zone initiale (comme PressionUz), ou une
         tache choisie sur la photo (point_axe), ou le point le plus haut (centre="sommet", sensible à une
         inclinaison de la membrane dans la reconstruction : un axe décalé donne des cartes en « 8 »)
    κc   direction circonférentielle : n ∧ (direction méridienne)
Sur l'axe (direction radiale indéfinie), κm = κc = courbure moyenne. Courbures en 1/m.

Contraintes de membrane (équilibre d'une membrane axisymétrique gonflée, p = pression relative) :
    σm = p / (2 h κc)
    σc = p / (2 h κc) · (2 − κm / κc)
avec h = h0 / J l'épaisseur actuelle (incompressibilité, J = rapport de surfaces / image 0). Sans h0, les
tensions de membrane Tm = σm h et Tc = σc h (N/m) sont calculées à la place.

La pression de chaque image est celle du capteur au temps de l'image (comme PressionUz : data_ali.txt,
temps lu dans le nom des images de video_extenso_left).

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


class Courbure:
    """Cartes de courbure (κm, κc) et de contraintes (σm, σc) d'un essai, pour les images choisies."""

    SOUS_DOSSIER_SORTIE = "courbure"
    METHODES = ("polynome", "rbf_polynome", "rbf")
    CENTRES = ("tache", "sommet")
    # facteur vers le pascal
    UNITES_PRESSION = {"Pa": 1.0, "hPa": 100.0, "kPa": 1e3, "MPa": 1e6, "mbar": 100.0, "bar": 1e5,
                       "psi": 6894.757, "mmHg": 133.322}

    def __init__(self,
                 # --- Essai ---
                 dossier_essai=None,        # ex. ../../Expériences/2026_10_29/essai1 ; None = <aujourd'hui>/essai1
                 source=None,               # reconstruction (Lpform_4, Lpform_4_corrige...) ; None = la première
                 # --- Surface ---
                 taille_grille=100,         # points de la grille par côté (grille de Deformation)
                 methode="polynome",        # "polynome" (conseillé), "rbf_polynome" ou "rbf"
                 degre=8,                   # polynome : degré total du polynôme
                 fonction_rbf=None,         # rbf : fonction de base radiale ; None = celle par défaut
                 lissage=0.0,               # rbf : lissage (0 = passe par les taches : courbure très bruitée)
                 masque="disque",           # "disque", "enveloppe" ou "aucun" (voir Deformation)
                 rayon_masque=0.9,          # × demi-largeur de la zone initiale ; < 1 écarte le bord du mors
                 centre="tache",            # axe du dôme : "tache" (point_axe) ou "sommet" (point le plus haut)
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

    RESULTATS = ("deformation", "champs", "pressions", "axe", "grille", "indice_axe")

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
        interp = "rbf_polynome" if self.methode == "polynome" else self.methode
        return Deformation(dossier_essai=self.dossier_essai, source=self.source,
                           taille_grille=self.taille_grille, interpolation=interp,
                           fonction_rbf=self.fonction_rbf if self.methode != "polynome" else None,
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
              + f" ; surface : {self.methode}" + (f" de degré {self.degre}" if self.methode == "polynome" else ""))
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

    # ----- calcul -----

    def calculer(self, num):
        """Champs de l'image num sur la grille (NaN hors du masque) : positions, courbures (1/m),
        rapport de surfaces J et, si demandé, épaisseur h (mm), tensions (N/m) et contraintes (MPa)."""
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

        # axe du dôme et directions méridienne / circonférentielle
        dedans = g["dedans"] & np.isfinite(r).all(axis=-1) & (J > 0)
        if self.centre == "sommet":
            z = np.where(dedans, r[..., 2], -np.inf)
            ic, jc = np.unravel_index(np.argmax(z), z.shape)
        else:                                             # nœud le plus proche de la position initiale de la tache
            d, j = self.deformation, self.indice_axe
            ic, jc = np.unravel_index(np.argmin(np.hypot(g["X"] - d.X[0, j], g["Y"] - d.Y[0, j])), g["X"].shape)
        xc, yc = r[ic, jc, 0], r[ic, jc, 1]
        radial = np.stack((r[..., 0] - xc, r[..., 1] - yc, np.zeros_like(J)), axis=-1)
        rho = np.linalg.norm(radial, axis=-1)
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
        champs["centre"] = np.array([xc, yc])
        champs["indice_centre"] = np.array([ic, jc])
        champs["pression"] = np.array(np.nan if self.pressions is None else self.pressions[num])
        return champs

    # ----- valeurs sur l'axe -----

    COLONNES_AXE = ("kappa_m", "kappa_c", "kappa_1", "kappa_2", "h", "tension_m", "tension_c", "sigma_m", "sigma_c")

    def _valeurs_axe(self, num, c):
        ic, jc = c["indice_centre"]
        return [num, float(c["pression"])] + [float(c[k][ic, jc]) if k in c else np.nan for k in self.COLONNES_AXE]

    def _enregistrer_axe(self):
        if not self.enregistrer_champs or not self.axe:
            return
        np.savetxt(self.dossier_sortie / "courbure_axe.txt", np.array(self.axe),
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
            fig.savefig(self.dossier_sortie / nom)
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
        axe = (f"tache {self.indice_axe}" if self.centre == "tache" else "sommet")
        fig.suptitle(f"{self.source} - image {num} / {nb - 1}{texte_p} - axe : {axe} (+)")
        self._finir_figure(fig, f"Courbures_contraintes_{num}-{nb}.svg")