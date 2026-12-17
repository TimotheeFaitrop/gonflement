"""Reconstruction 3D des taches appariées (Lp_final.npy) avec un étalonnage stéréo.

Remplace detect3D_Lagrange.py, detect3D_Soloff.py et detect3D_Zernike.py : une seule
classe, la méthode d'étalonnage est un paramètre.

Organisation des dossiers (dossier_essai = ex. Expériences/<date>/essai1, choisi par l'utilisateur) :
    <date>/essai1/appariemment_et_suivi/Lp_final.npy   taches appariées (entrée)
    <date>/essai1/reconstruction/Lpform_4/             résultats 3D (X3d.txt, Y3d.txt, Z3d.txt, figures)
    <date>/essai1/reconstruction/SC_10/Gonflement.gif      GIF du gonflement (méthode gif)
    <date>/essai1/mesure/                              images (seulement pour Zernike : taille des caméras)
    <date>/Results_Calib/Lpform_4/                     étalonnage, cherché dans l'essai puis ses parents
Les noms des sous-dossiers sont des constantes de la classe (SOUS_DOSSIER_*).
"""
import json
import os
import re
import sys
import time
from pathlib import Path

import matplotlib.colors as mcolors
import matplotlib.pyplot as plt
import numpy as np

# pycaso.py fait "import solve_library" (sans "Pycaso.") : le dossier Pycaso,
# celui qui contient ce fichier, doit donc être dans sys.path avant de l'importer.
_pycaso_dir = str(Path(__file__).resolve().parent)
if _pycaso_dir not in sys.path:
    sys.path.insert(0, _pycaso_dir)
from Pycaso import pycaso as pcs
from Pycaso import data_library as data
from Pycaso.calibration_class import Calibration   # dimensions de la mire (Zernike)
from Pycaso.fichiers import chemin_libre


def _modele_stereocomplex(dossier):
    """Modèle StereoComplex d'un dossier SC_<n> (voir interface_gonflement/stereo_complex.py)."""
    try:
        from interface_gonflement.stereo_complex import Modele3D
    except ImportError:                 # lancé depuis un autre dossier que la racine du projet
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "interface_gonflement"))
        from stereo_complex import Modele3D
    return Modele3D(dossier)


def _modele_opencv(dossier):
    """Modèle OpenCV d'un dossier CV_<n> (voir interface_gonflement/opencv_stereo.py)."""
    try:
        from interface_gonflement.opencv_stereo import ModeleOpenCV
    except ImportError:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "interface_gonflement"))
        from opencv_stereo import ModeleOpenCV
    return ModeleOpenCV(dossier)


class Detect3D:
    """Coordonnées 3D de toutes les taches, pour toutes les images."""

    # méthode : (sous-dossier de l'étalonnage, fichiers de constantes, degré par défaut)
    METHODES = {
        "StereoComplex": ("SC_{}", ("model.json", "repere_mire.npz", "weights.npz"), 10),
        "OpenCV":   ("CV_{}", ("opencv_stereo.npz",), 5),
        "Lagrange": ("Lpform_{}", ("L_constants.npy",), 4),
        "Soloff":   ("Spform_{}", ("S_constants0.npy", "S_constants.npy"), 555),
        "Zernike":  ("nZ_{}",     ("A_Zernike.npy",), 12),
    }
    NOMS_DOSSIER_CALIB = ("Results_Calib", "results_calib")
    SOUS_DOSSIER_ENTREE = "appariemment_et_suivi"   # contient Lp_final.npy
    SOUS_DOSSIER_SORTIE = "reconstruction"          # reçoit les résultats 3D
    SOUS_DOSSIER_MESURE = ""                  # images (Zernike seulement)
    # dossier où l'explorateur « … » de l'interface commence la recherche (absolu ou relatif au
    # dossier d'exécution ; "~" accepté). S'il n'existe pas, on remonte au premier parent existant.
    DOSSIER_PARCOURIR = "../../Expériences"
    FICHIER_INFOS = "reconstruction_infos.json"   # méthode, degré de la reconstruction
    SOLOFF_METHODE = "curve_fit"          # méthode de résolution de Soloff_identification

    def __init__(self,
                 # --- Essai à traiter ---
                 dossier_essai=None,        # ex. ../../Expériences/2026_10_29/essai1 ; None = <aujourd'hui>/essai1
                 # --- Étalonnage ---
                 methode="StereoComplex",   # "StereoComplex" (interface de la machine) ou Pycaso :
                                            # "Lagrange", "Soloff", "Zernike"
                 degre=None,                # degré du polynôme ; None = valeur par défaut de la méthode
                 dossier_calib=None,        # dossier d'étalonnage (results_calib) à utiliser en priorité ;
                                            # None = Results_Calib cherché dans l'essai puis au-dessus
                 etat_plat=True,           # True : lit Lp_final_corrige.npy (image 0 = état plat, voir
                                            # correction_class) et écrit dans reconstruction/<tag>_corrige
                 # --- Figures ---
                 images_a_tracer=(-1,),     # images tracées : 0 = état plat (seulement avec etat_plat),
                                            # 1..n = photos de l'essai, -1 = dernière
                 affichage_z="plan",        # axe vertical des figures (voir AFFICHAGES_Z) :
                                            # "position" (z brut, axe automatique), "plan" (z − plan médian
                                            # de l'image 0) ou "deplacement" (z − z de chaque tache à l'image 0)
                 redresser_plan=True,       # rotation remettant à l'horizontal le plan moyen de l'image 0
                                            # (toutes les images subissent la même rotation)
                 inverser_z=True,           # changer le signe de Z (dôme vers le haut)
                 exclusions_manuelles=True, # ne pas tracer les taches exclues à la main (retouche_gui)
                 couleurs_fixes=False,      # échelle de couleur fixe (sinon : min/max des données)
                 z_min=-10.0,               # bas de l'échelle fixe (mm), violet foncé
                 z_bleu=0.0,                # Z (mm) affiché en bleu
                 z_jaune=30.0,              # Z (mm) affiché en jaune
                 z_max=50.0,               # haut de l'échelle fixe (mm), jaune vif
                 enregistrer_figures=True,  # enregistrer les figures en .svg dans dossier_sortie
                 afficher_figures=True):    # ouvrir les figures à l'écran
        if methode not in self.METHODES:
            raise ValueError(f"Méthode inconnue : {methode} (choix : {', '.join(self.METHODES)})")
        self.dossier_essai = dossier_essai or self.chemin_par_defaut(time.strftime("%Y_%m_%d"))
        self.methode = methode
        self.degre = self.METHODES[methode][2] if degre is None else degre
        self.images_a_tracer = tuple(images_a_tracer)
        if affichage_z not in self.AFFICHAGES_Z:
            raise ValueError(f"affichage_z : {', '.join(self.AFFICHAGES_Z)} (pas {affichage_z})")
        self.affichage_z = affichage_z
        self.inverser_z = inverser_z
        self.redresser_plan = redresser_plan
        self.exclusions_manuelles = exclusions_manuelles
        self.etat_plat = etat_plat
        self.dossier_calib = dossier_calib
        self.couleurs_fixes = couleurs_fixes
        self.z_min = z_min
        self.z_bleu = z_bleu
        self.z_jaune = z_jaune
        self.z_max = z_max
        self.enregistrer_figures = enregistrer_figures
        self.afficher_figures = afficher_figures

    RESULTATS = ("X", "Y", "Z")
    # affichage de l'axe vertical : libellé (figures et interface)
    AFFICHAGES_Z = {
        "position": "position z non corrigée",
        "plan": "position z corrigée par le plan médian de l'image 0 (état plat s'il existe, sinon 1re image flambée)",
        "deplacement": "déplacement par rapport au z de chaque tache à l'image 0",
    }

    def parametres(self):
        """Paramètres sous forme de dictionnaire (pour affichage)."""
        return {k: v for k, v in vars(self).items() if k not in self.RESULTATS}

    # ----- chemins -----

    @staticmethod
    def chemin_par_defaut(date):
        """Dossier d'essai proposé pour une date donnée."""
        return f"../../Expériences/{date}/essai1"

    @property
    def dossier_entree(self):
        """<essai>/appariemment_et_suivi : contient Lp_final.npy."""
        return Path(self.dossier_essai) / self.SOUS_DOSSIER_ENTREE

    FICHIER_LP, FICHIER_LP_CORRIGE = "Lp_final.npy", "Lp_final_corrige.npy"
    FICHIER_CORRECTION = "correction_infos.json"   # écrit par la correction ; recopié dans <tag>_corrige
    SUFFIXE_CORRIGE = "_corrige"

    @property
    def fichier_Lp(self):
        """Lp_final.npy, ou Lp_final_corrige.npy si etat_plat (image 0 = état plat)."""
        return self.dossier_entree / (self.FICHIER_LP_CORRIGE if self.etat_plat else self.FICHIER_LP)

    @property
    def tag(self):
        """Nom du sous-dossier de la méthode : SC_10, Lpform_4, Spform_555, nZ_12..."""
        return self.METHODES[self.methode][0].format(self.degre)

    @property
    def dossier_sortie(self):
        """<essai>/reconstruction/<tag> (ou <tag>_corrige avec l'état plat) : un sous-dossier par méthode."""
        return (Path(self.dossier_essai) / self.SOUS_DOSSIER_SORTIE
                / (self.tag + (self.SUFFIXE_CORRIGE if self.etat_plat else "")))

    @property
    def dossier_mesure(self):
        """<essai>/mesure : images, utilisées seulement par Zernike (taille des caméras)."""
        return Path(self.dossier_essai) / self.SOUS_DOSSIER_MESURE

    def dossiers_calib(self):
        """Dossiers Results_Calib trouvés dans l'essai ou au-dessus, du plus proche au plus loin."""
        trouves = []
        if self.dossier_calib and Path(self.dossier_calib).is_dir():      # dossier imposé : en premier
            trouves.append(Path(self.dossier_calib).resolve())
        essai = Path(self.dossier_essai).resolve()
        for parent in [essai, *essai.parents]:
            for nom in self.NOMS_DOSSIER_CALIB:
                d = parent / nom
                if d.is_dir() and d not in trouves:
                    trouves.append(d)
        return trouves

    def _complet(self, dossier, methode):
        return all((dossier / f).is_file() for f in self.METHODES[methode][1])

    def dossier_constantes(self):
        """Dossier de l'étalonnage (méthode, degré) le plus proche, ou None."""
        for d in self.dossiers_calib():
            cand = d / self.tag
            if self._complet(cand, self.methode):
                return cand
        return None

    def degres_disponibles(self, methode=None):
        """Degrés pour lesquels un étalonnage complet de cette méthode existe."""
        methode = methode or self.methode
        modele = self.METHODES[methode][0]
        prefixe = modele.split("{}")[0]
        degres = set()
        for d in self.dossiers_calib():
            for cand in d.glob(modele.format("*")):
                m = re.fullmatch(re.escape(prefixe) + r"(\d+)", cand.name)
                if m and self._complet(cand, methode):
                    degres.add(int(m.group(1)))
        return sorted(degres)

    def infos_Lp(self):
        """(nombre d'images, nombre de points) de Lp_final.npy, ou None s'il n'existe pas."""
        if not self.fichier_Lp.is_file():
            return None
        Lp = np.load(self.fichier_Lp, allow_pickle=True, mmap_mode="r")
        return Lp.shape[0], Lp.shape[2]

    # ----- point d'entrée -----

    def lancer(self):
        """Coordonnées 3D de toutes les images ; enregistre X3d/Y3d/Z3d.txt et les figures.

        Renvoie X, Y, Z : tableaux (images, points). Restent aussi en attributs.
        """
        if not self.fichier_Lp.is_file():
            if self.etat_plat:
                raise FileNotFoundError(f"{self.fichier_Lp} introuvable : lancer d'abord la correction par "
                                        "l'état plat (ou décocher « état plat »).")
            raise FileNotFoundError(f"{self.fichier_Lp} introuvable : lancer d'abord la détection des taches "
                                    f"(Lp_final.npy attendu dans {self.dossier_entree}).")
        constantes = self.charger_constantes()
        Lp = np.load(self.fichier_Lp, allow_pickle=True)

        X, Y, Z = [], [], []
        for i, (gauche, droite) in enumerate(Lp):
            print(f"Identification 3D ({self.methode}) : image {i + 1} / {len(Lp)}", end="\r")
            x, y, z = self.identifier(gauche, droite, constantes)
            X.append(x); Y.append(y); Z.append(z)
        print()
        self.X, self.Y, self.Z = (np.array(v, dtype=float) for v in (X, Y, Z))

        self.enregistrer()
        if self.enregistrer_figures or self.afficher_figures:
            for n in self.images_a_tracer:
                self.tracer(n)
        return self.X, self.Y, self.Z

    # ----- étalonnage -----

    def charger_constantes(self):
        """Constantes de l'étalonnage choisi (plus la taille des caméras pour Zernike)."""
        d = self.dossier_constantes()
        if d is None:
            cherches = [str(c / self.tag) for c in self.dossiers_calib()] or \
                       ["(aucun dossier Results_Calib au-dessus de l'essai)"]
            raise FileNotFoundError(f"Étalonnage {self.methode} {self.tag} introuvable "
                                    f"({', '.join(self.METHODES[self.methode][1])}).\nCherché :\n  "
                                    + "\n  ".join(cherches))
        print(f"Étalonnage {self.methode} : {d}")
        if self.methode == "StereoComplex":     # modèle de rayons + passage au repère de la mire
            return [_modele_stereocomplex(d)]
        if self.methode == "OpenCV":            # sténopé + distorsion, pose dans le repère de Pycaso
            return [_modele_opencv(d)]
        constantes = [np.load(d / f) for f in self.METHODES[self.methode][1]]
        if self.methode == "Zernike":
            constantes.append(self.taille_cameras(d))
        return constantes

    def taille_cameras(self, dossier_calib):
        """Dimensions des caméras, nécessaires à Zernike_identification."""
        return data.cameras_size(
            cam1_folder=os.path.join(str(self.dossier_mesure), "video_extenso_left", ""),
            cam2_folder=os.path.join(str(self.dossier_mesure), "video_extenso_right", ""),
            name="calibration",
            saving_folder=str(dossier_calib) + "/",
            ncx=Calibration.NCX, ncy=Calibration.NCY, sqr=Calibration.SQR)

    def identifier(self, gauche, droite, constantes):
        """Points 3D (x, y, z) des taches d'une image."""
        if self.methode in ("StereoComplex", "OpenCV"):
            (modele,) = constantes
            return modele.triangulation(gauche, droite)
        if self.methode == "Lagrange":
            (L_constants,) = constantes
            return pcs.Lagrange_identification(gauche, droite, L_constants, self.degre)
        if self.methode == "Soloff":
            S_constants0, S_constants = constantes
            return pcs.Soloff_identification(gauche, droite, S_constants0, S_constants,
                                             Soloff_pform=self.degre, method=self.SOLOFF_METHODE)
        A_constant, C_dim = constantes
        return pcs.Zernike_identification(gauche, droite, A_constant, self.degre, C_dim)

    # ----- résultats -----

    def enregistrer(self):
        self.dossier_sortie.mkdir(parents=True, exist_ok=True)
        for nom, val in (("X3d", self.X), ("Y3d", self.Y), ("Z3d", self.Z)):
            np.savetxt(self.dossier_sortie / f"{nom}.txt", val)
        # méthode utilisée : relus par la correction (reconstruction de l'état plat)
        with open(self.dossier_sortie / self.FICHIER_INFOS, "w", encoding="utf-8") as f:
            json.dump({"methode": self.methode, "degre": self.degre,
                       "etalonnage": str(self.dossier_constantes()), "etat_plat": bool(self.etat_plat)},
                      f, indent=1, ensure_ascii=False)
        marque = self.dossier_sortie / self.FICHIER_CORRECTION
        if self.etat_plat:          # marque d'une source corrigée (lue par la déformation et l'anisotropie)
            source = self.dossier_entree / self.FICHIER_CORRECTION
            marque.write_text(source.read_text(encoding="utf-8") if source.is_file() else "{}", encoding="utf-8")
        elif marque.is_file():
            marque.unlink()
        print(f"X3d.txt, Y3d.txt, Z3d.txt enregistrés dans {self.dossier_sortie} "
              f"({self.X.shape[0]} images, {self.X.shape[1]} points)")

    # places de z_bleu et z_jaune dans viridis (0 = violet foncé, 0.25 = bleu, 0.9 = jaune, 1 = jaune vif)
    POSITION_BLEU = 0.25
    POSITION_JAUNE = 0.9

    def norme_couleurs(self):
        """Normalisation de la colormap : None (automatique) ou échelle fixe par morceaux.

        L'échelle va de z_min à z_max ; z_bleu tombe à POSITION_BLEU (bleu) et z_jaune à
        POSITION_JAUNE (jaune), linéairement entre ces points. Hors [z_min, z_max] : couleur du bout.
        """
        if not self.couleurs_fixes:
            return None
        zs = [self.z_min, self.z_bleu, self.z_jaune, self.z_max]
        if not all(a < b for a, b in zip(zs, zs[1:])):
            raise ValueError(f"Échelle de couleur : il faut z_min < z_bleu < z_jaune < z_max ({zs})")
        ps = [0.0, self.POSITION_BLEU, self.POSITION_JAUNE, 1.0]
        return mcolors.FuncNorm((lambda z: np.interp(z, zs, ps, left=-0.01, right=1.01),
                                 lambda p: np.interp(p, ps, zs)),
                                vmin=self.z_min, vmax=self.z_max)

    def ligne_image(self, n):
        """Numéro d'image (0 = état plat, 1..n = photos de l'essai ; -1 = dernière) -> ligne de X, Y, Z."""
        nb = len(self.X)
        if n < 0:
            return range(nb)[n]
        if not self.etat_plat:
            if n == 0:
                raise IndexError("Image 0 (état plat) : disponible seulement avec l'état plat")
            n -= 1                                         # Lp_final.npy : ligne 0 = photo 1 de l'essai
        return range(nb)[n]

    def plan_reference(self):
        """Plan médian des taches de l'image 0 : coefficients (a, b, c) de z = a + b x + c y.

        Ajusté par moindres carrés sur les taches valides et non exclues, en écartant à chaque passe
        celles à plus de 5 écarts robustes (médiane des écarts absolus) du plan : une tache aberrante
        ne le fait ni monter ni pencher. Image 0 = état plat (source corrigée), sinon 1re image flambée.
        """
        x, y, z = self.xyz_redresse(0)      # image 0 déjà redressée si redresser_plan
        return self._ajuster_plan(x, y, z)

    def _masque_exclus(self, n):
        """Taches exclues à la main (True = exclue) ; aucune si exclusions_manuelles est faux."""
        if not self.exclusions_manuelles:
            return np.zeros(n, dtype=bool)
        from Pycaso.retouche_class import ExclusionsTaches
        return ExclusionsTaches(self.dossier_essai, self.dossier_sortie.name).masque_colonnes(n)

    def _ajuster_plan(self, x, y, z):
        """Plan médian robuste z = a + b x + c y d'un nuage (voir plan_reference)."""
        ok = np.isfinite(x) & np.isfinite(y) & np.isfinite(z) & ~self._masque_exclus(len(x))
        if ok.sum() < 3:
            return np.array([np.nanmedian(z) if np.isfinite(z).any() else 0.0, 0.0, 0.0])
        A = np.column_stack((np.ones(ok.sum()), x[ok], y[ok]))
        zz = z[ok]
        garde = np.ones(len(zz), dtype=bool)
        for _ in range(10):
            coef = np.linalg.lstsq(A[garde], zz[garde], rcond=None)[0]
            r = zz - A @ coef
            ecart = 1.4826 * np.median(np.abs(r[garde]))
            nouveau = np.abs(r) <= max(5 * ecart, 1e-9)
            if np.array_equal(nouveau, garde) or nouveau.sum() < 3:
                break
            garde = nouveau
        return coef

    def rotation_plan(self):
        """(R, centre) : rotation qui remet à l'horizontal le plan moyen de l'image 0.

        Le plan médian (voir _ajuster_plan) est calculé sur les points bruts de l'image 0 ; la
        rotation amène sa normale sur l'axe Z, autour du centre des taches valides de l'image 0
        (le z moyen est donc conservé). Renvoie (None, None) si le plan est déjà horizontal.
        """
        x, y, z = self.X[0], self.Y[0], self.Z[0]
        a, b, c = self._ajuster_plan(x, y, z)
        if b == 0 and c == 0:
            return None, None
        ok = np.isfinite(x) & np.isfinite(y) & ~self._masque_exclus(len(x))
        xm, ym = x[ok].mean(), y[ok].mean()
        centre = np.array([xm, ym, a + b * xm + c * ym])
        n = np.array([-b, -c, 1.0])
        n /= np.linalg.norm(n)
        v = np.array([n[1], -n[0], 0.0])                  # n × (0, 0, 1)
        K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
        R = np.eye(3) + K + K @ K / (1 + n[2])            # formule de Rodrigues (n[2] > 0)
        return R, centre

    def xyz_redresse(self, ligne):
        """x, y, z d'une image ; avec redresser_plan, après rotation qui rend horizontal le plan
        moyen de l'image 0 (la même rotation pour toutes les images, déformations conservées)."""
        x, y, z = self.X[ligne], self.Y[ligne], self.Z[ligne]
        if not self.redresser_plan:
            return x, y, z
        R, centre = self.rotation_plan()
        if R is None:
            return x, y, z
        P = (np.column_stack((x, y, z)) - centre) @ R.T + centre
        return P[:, 0], P[:, 1], P[:, 2]

    def points_image(self, ligne, plan=None):
        """Points affichables d'une image (ligne de X, Y, Z) : x, y, z sans les taches invalides ni
        exclues à la main, avec Z corrigé selon affichage_z et inverser_z.

        plan : coefficients du plan médian (voir plan_reference) ; None = calculé ici si besoin
        (le passer évite de le recalculer pour chaque image).
        """
        x, y, z = self.xyz_redresse(ligne)
        if self.affichage_z == "plan":     # même plan retiré à toutes les images (nouveau tableau)
            a, b, c = plan if plan is not None else self.plan_reference()
            z = z - (a + b * x + c * y)
        elif self.affichage_z == "deplacement":
            z = z - self.xyz_redresse(0)[2]   # chaque tache : z − son z à l'image 0
        if self.inverser_z:
            z = -z
        ok = np.isfinite(x) & np.isfinite(y) & np.isfinite(z) & ~self._masque_exclus(len(x))
        return x[ok], y[ok], z[ok]

    # ----- GIF du gonflement -----

    FICHIER_GIF = "Gonflement.gif"
    VUE_GIF = (25, -60)                    # élévation, azimut de la caméra virtuelle

    def charger_resultats(self):
        """Relit X3d.txt, Y3d.txt, Z3d.txt du dossier de sortie (si la reconstruction n'est pas en mémoire)."""
        if all(hasattr(self, k) for k in self.RESULTATS):
            return
        manquants = [f"{k}3d.txt" for k in self.RESULTATS if not (self.dossier_sortie / f"{k}3d.txt").is_file()]
        if manquants:
            raise FileNotFoundError(
                f"{', '.join(manquants)} introuvable dans {self.dossier_sortie}\n"
                "Lancer d'abord la reconstruction 3D (bouton « Lancer »), avec les mêmes réglages "
                "(méthode, degré, état plat).")
        self.X, self.Y, self.Z = (np.loadtxt(self.dossier_sortie / f"{k}3d.txt", ndmin=2)
                                  for k in self.RESULTATS)

    _cache_infos = {}                     # (fichier, date, taille) -> (images, points)

    def infos_reconstruction(self):
        """(nombre d'images, nombre de points) de la reconstruction enregistrée (X3d/Y3d/Z3d.txt du
        dossier de sortie), ou None s'il en manque un (reconstruction pas encore faite)."""
        fichiers = [self.dossier_sortie / f"{k}3d.txt" for k in self.RESULTATS]
        if not all(f.is_file() for f in fichiers):
            return None
        st = fichiers[0].stat()
        cle = (str(fichiers[0]), st.st_mtime_ns, st.st_size)
        if cle not in self._cache_infos:                  # évite de relire le fichier à chaque appel
            nb, pts = 0, 0
            with open(fichiers[0], encoding="utf-8") as f:
                for ligne in f:
                    if ligne.strip():
                        nb += 1
                        pts = pts or len(ligne.split())
            self._cache_infos[cle] = (nb, pts)
        return self._cache_infos[cle]

    def preparer_gif(self, images=None):
        """Ce qui est commun à toutes les images du GIF : nuages de points, axes et échelle de
        couleur identiques pour toutes (sinon le dôme ne « gonflerait » pas à l'écran).

        images : numéros d'image comme images_a_tracer (0 = état plat, 1..n = photos, -1 = dernière) ;
        None = toutes, dans l'ordre de l'essai. Renvoie un dictionnaire pour dessiner_trame.
        """
        from matplotlib.cm import ScalarMappable

        self.charger_resultats()
        if images:
            lignes = []
            for n in images:
                try:
                    lignes.append(self.ligne_image(n))
                except IndexError as e:
                    raise ValueError(f"Image {n} hors limites ({e})") from None
        else:
            lignes = list(range(len(self.X)))
        if not lignes:
            raise ValueError("Aucune image à mettre dans le GIF")

        plan = self.plan_reference() if self.affichage_z == "plan" else None
        nuages = [self.points_image(ligne, plan) for ligne in lignes]
        tous = [np.concatenate([nuage[i] for nuage in nuages]) for i in range(3)]
        if tous[0].size == 0:
            raise ValueError("Aucune tache valide à tracer")

        # x et y comme tracer() (élargis si les données sortent), même étendue en x et en y ;
        # z d'après l'ensemble des images
        def limites(v):
            return min(-10.0, v.min() - 5), max(90.0, v.max() + 5)
        (xa, xb), (ya, yb) = limites(tous[0]), limites(tous[1])
        demi = max(xb - xa, yb - ya) / 2
        zmin, zmax = float(tous[2].min()), float(tous[2].max())
        marge = 0.05 * max(zmax - zmin, 1.0)
        norme = self.norme_couleurs() or mcolors.Normalize(vmin=zmin, vmax=max(zmax, zmin + 1e-9))
        carte = ScalarMappable(norm=norme, cmap="viridis")
        carte.set_array([])
        return {
            "lignes": lignes, "nuages": nuages, "norme": norme, "carte": carte,
            "xlim": ((xa + xb) / 2 - demi, (xa + xb) / 2 + demi),
            "ylim": ((ya + yb) / 2 - demi, (ya + yb) / 2 + demi),
            "zlim": (zmin - marge, zmax + marge),
            "quoi": {"position": "Z", "plan": "Z − plan médian de l'image 0",
                     "deplacement": "déplacement Z / image 0"}[self.affichage_z],
            "derniere": len(self.X) - 1 if self.etat_plat else len(self.X),
        }

    def dessiner_trame(self, fig, ctx, k, vue=None):
        """Dessine dans fig l'image k (0..n-1) du GIF préparé par preparer_gif ; renvoie les axes 3D.

        vue : (élévation, azimut) en degrés de la caméra virtuelle ; None = VUE_GIF.
        """
        elev, azim = vue or self.VUE_GIF
        ligne = ctx["lignes"][k]
        x, y, z = ctx["nuages"][k]
        num = ligne if self.etat_plat else ligne + 1
        ax = fig.add_subplot(projection="3d")
        ax.view_init(elev=elev, azim=azim)
        ax.grid(visible=True, color="grey", linestyle="-.", linewidth=0.3, alpha=0.2)
        ax.set_xlabel("X"); ax.set_ylabel("Y"); ax.set_zlabel("Z")
        ax.set_xlim(*ctx["xlim"]); ax.set_ylim(*ctx["ylim"]); ax.set_zlim(*ctx["zlim"])
        ax.set_box_aspect((1, 1, 0.4))
        ax.scatter3D(x, y, z, alpha=0.8, c=z, cmap="viridis", norm=ctx["norme"], s=12)
        ax.set_title(f"{self.methode} {self.tag} - image {num} / {ctx['derniere']}\n{ctx['quoi']} (mm), "
                     f"{len(x)} points", fontsize=10)
        cbar = fig.colorbar(ctx["carte"], ax=ax, shrink=0.5, aspect=8,
                            extend="both" if self.couleurs_fixes else "neither")
        if self.couleurs_fixes:
            cbar.set_ticks([self.z_min, self.z_bleu, self.z_jaune, self.z_max])
            cbar.set_ticklabels([f"{v:g}" for v in (self.z_min, self.z_bleu, self.z_jaune, self.z_max)])
        return ax

    def gif(self, images=None, fps=10.0, dpi=80, pause_fin=1.5, fichier=None, progression=None, vue=None):
        """GIF du gonflement : une image par photo de l'essai, mêmes axes et même échelle de couleur
        pour toutes.

        images      numéros d'image comme images_a_tracer ; None = toutes, dans l'ordre de l'essai
        fps         images par seconde
        dpi         résolution (la figure fait 8 × 6 pouces)
        pause_fin   durée supplémentaire (s) sur la dernière image
        fichier     chemin du GIF ; None = <dossier de sortie>/Gonflement.gif
        progression fonction (k, n) appelée après chaque image
        vue         (élévation, azimut) en degrés du point de vue ; None = VUE_GIF
        Utilise X3d/Y3d/Z3d de la reconstruction (relus du disque si besoin), les mêmes options
        d'axe vertical (affichage_z), d'inversion de Z, d'exclusions et d'échelle de couleur que tracer().
        Renvoie le chemin du GIF.
        """
        from PIL import Image
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.figure import Figure

        if fps <= 0:
            raise ValueError("Images par seconde : doit être > 0")
        ctx = self.preparer_gif(images)
        n = len(ctx["lignes"])
        trames = []
        for k in range(n):
            fig = Figure(figsize=(8, 6), dpi=dpi)
            FigureCanvasAgg(fig)                           # rendu hors écran : pas de fenêtre
            self.dessiner_trame(fig, ctx, k, vue)
            fig.canvas.draw()
            rgba = np.asarray(fig.canvas.buffer_rgba())
            trames.append(Image.fromarray(rgba[..., :3].copy()).quantize(colors=256))
            if progression:
                progression(k + 1, n)

        duree = round(1000 / fps)
        durees = [duree] * len(trames)
        durees[-1] += round(pause_fin * 1000)
        chemin = Path(fichier) if fichier else self.dossier_sortie / self.FICHIER_GIF
        chemin.parent.mkdir(parents=True, exist_ok=True)
        trames[0].save(chemin, save_all=True, append_images=trames[1:], duration=durees, loop=0,
                       disposal=2)
        print(f"GIF enregistré : {chemin} ({len(trames)} images, {fps:g} images/s)")
        return chemin

    def tracer(self, n):
        """Nuage 3D de l'image n (0 = état plat, 1..n = photos de l'essai ; -1 = dernière)."""
        ligne = self.ligne_image(n)
        num = ligne if self.etat_plat else ligne + 1       # numéro affiché (titre, nom du fichier)
        derniere = len(self.X) - 1 if self.etat_plat else len(self.X)
        x, y, z = self.points_image(ligne)

        fig = plt.figure(figsize=(16, 9))
        ax = plt.axes(projection="3d")
        ax.grid(visible=True, color="grey", linestyle="-.", linewidth=0.3, alpha=0.2)
        ax.set_xlabel("X"); ax.set_ylabel("Y"); ax.set_zlabel("Z")
        ax.set_xlim(-10, 90); ax.set_ylim(-10, 90)
        if self.affichage_z != "position":  # plan / déplacement : axe vertical fixé ; position : automatique
            ax.set_zlim(-10, 90)
        sctt = ax.scatter3D(x, y, z, alpha=0.8, c=z, cmap=plt.get_cmap("viridis"),
                            norm=self.norme_couleurs())
        ax.set_box_aspect((1, 1, 0.4))
        try:
            ax.set_aspect("equal")
        except NotImplementedError:        # anciennes versions de matplotlib
            pass
        quoi = {"position": "Z", "plan": "Z − plan médian de l'image 0",
                "deplacement": "déplacement Z / image 0"}[self.affichage_z]
        plt.title(f"{self.methode} {self.tag} - image {num} / {derniere} - {quoi} (mm), "
                  f"{len(x)} points")
        cbar = fig.colorbar(sctt, ax=ax, shrink=0.5, aspect=5,
                            extend="both" if self.couleurs_fixes else "neither")
        if self.couleurs_fixes:            # échelle par morceaux : graduer seulement les 4 valeurs
            cbar.set_ticks([self.z_min, self.z_bleu, self.z_jaune, self.z_max])
            cbar.set_ticklabels([f"{v:g}" for v in (self.z_min, self.z_bleu, self.z_jaune, self.z_max)])
        if self.enregistrer_figures:
            plt.savefig(chemin_libre(self.dossier_sortie / f"Déplacement_{num}-{derniere}.svg"))
        if self.afficher_figures:
            plt.show()
        plt.close(fig)