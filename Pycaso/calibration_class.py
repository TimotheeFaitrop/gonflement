"""Calibration stéréo : StereoComplex (modèle de rayons), OpenCV (sténopé + distorsion)
ou Pycaso (Lagrange / Soloff / Zernike).

Les hauteurs du plateau (z de départ, pas, z final) sont lues dans hauteurs_calibration.txt,
écrit par le programme d'acquisition dans le dossier des images de calibration (voir
Calibration.lire_hauteurs). Après chaque calcul, une ligne « Calcul … » y est ajoutée.
"""

import importlib.util
import re
import time
import sys
from glob import glob
from pathlib import Path

import cv2
import matplotlib.pyplot as plt
import numpy as np

# pycaso.py fait "import solve_library" (import absolu) :
# le dossier Pycaso doit être dans sys.path avant de l'importer.
_spec = importlib.util.find_spec("Pycaso")
if _spec is not None and _spec.submodule_search_locations:
    _pycaso_dir = list(_spec.submodule_search_locations)[0]
    if _pycaso_dir not in sys.path:
        sys.path.insert(0, _pycaso_dir)

try:
    from Pycaso import pycaso as pcs
except ModuleNotFoundError as err:  # fichier lancé depuis l'intérieur de Pycaso/
    if err.name != "Pycaso":
        raise
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import pycaso as pcs


def _stereo_complex():
    """Module interface_gonflement/stereo_complex.py (calibration StereoComplex)."""
    try:
        from interface_gonflement import stereo_complex
    except ImportError:                 # lancé depuis un autre dossier que la racine du projet
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "interface_gonflement"))
        import stereo_complex
    return stereo_complex


def _opencv_stereo():
    """Module interface_gonflement/opencv_stereo.py (calibration OpenCV)."""
    try:
        from interface_gonflement import opencv_stereo
    except ImportError:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "interface_gonflement"))
        import opencv_stereo
    return opencv_stereo


def _module_pycaso(nom):
    """Module du dossier Pycaso (calibration_vues, renommage), quel que soit le dossier de lancement."""
    import importlib
    try:
        return importlib.import_module(f"Pycaso.{nom}")
    except ModuleNotFoundError as err:
        if err.name != "Pycaso":
            raise
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        return importlib.import_module(nom)


class Calibration:
    """Calibration stéréo avec cinq méthodes interchangeables."""

    METHODS = ("StereoComplex", "OpenCV", "Lagrange", "Soloff", "Zernike")
    METHODES_VUES_INCLINEES = ("StereoComplex", "OpenCV")   # celles qui utilisent les vues inclinées
    DEGRES_OPENCV = (5, 8, 12, 14)                          # coefficients de distorsion
    METHODES_PYCASO = ("Lagrange", "Soloff", "Zernike")
    METHODES_COINS = ("hessienne", "charuco", "ray2d")      # localisation des coins (Pycaso)
    FICHIER_COINS = "coins.json"            # méthode des coins, écrit dans le dossier de la calibration

    # Mire ChArUco de la halle CISIT (celle des plans z)
    NCX = 12      # nombre de carrés en x
    NCY = 12      # nombre de carrés en y
    SQR = 7.5     # taille d'un carré, en mm

    # Origine des données : "CISIT" (halle, plans z + vues inclinées éventuelles, mire 12 × 12)
    # ou "GC" (vues inclinées seules, mire 11 × 8 DICT_4X4_50, noms 003_L.tif / 00002_R.tif)
    DONNEES = ("CISIT", "GC")
    LIBELLES_DONNEES = {"CISIT": "données Halle CISIT", "GC": "données GC"}
    METHODES_GC = ("OpenCV", "Lagrange", "Soloff", "Zernike")   # sans plans z ni z_list

    RESULTS_FOLDER = "results_calib"   # créé à côté du dossier des images
    DOSSIER_VUES_INCLINEES = "Vues_inclinees"   # à côté du dossier des images (comme le module 0)

    FICHIER_HAUTEURS = "hauteurs_calibration.txt"    # écrit par l'acquisition, dans path_images

    def __init__(self, path_images, z_list,
                 left_subfolder="video_extenso_left",
                 right_subfolder="video_extenso_right",
                 show_plot=True,
                 date=None,                 # pour les titres ; None = celle de hauteurs_calibration.txt
                 vues_inclinees=None,       # dossier des vues inclinées (StereoComplex), None = aucune
                 methode_coins="hessienne", # Pycaso : "hessienne" (historique), "charuco" ou "ray2d"
                 rejet_aberrants=None,      # Lagrange / Zernike : rejet à k écarts robustes (None = aucun)
                 donnees="CISIT"):          # "CISIT" ou "GC" (vues inclinées seules, voir DONNEES)
        if donnees not in self.DONNEES:
            raise ValueError(f"donnees : {', '.join(self.DONNEES)} (pas {donnees})")
        self.donnees = donnees
        self.path_images = Path(path_images)
        self.z_list = np.asarray(z_list if z_list is not None else [])
        if date is None:
            date = (self.lire_hauteurs(path_images) or {}).get("date") or self.path_images.resolve().name
        self.date = date
        self.left_subfolder = left_subfolder
        self.right_subfolder = right_subfolder
        self.show_plot = show_plot
        self.vues_inclinees = Path(vues_inclinees) if vues_inclinees else None
        if self.donnees == "GC" and self.vues_inclinees is None:
            self.vues_inclinees = self.vues_gc_for(self.path_images)
        if methode_coins not in self.METHODES_COINS:
            raise ValueError(f"methode_coins : {', '.join(self.METHODES_COINS)} (pas {methode_coins})")
        self.methode_coins = methode_coins
        self.rejet_aberrants = float(rejet_aberrants) if rejet_aberrants else None

    @staticmethod
    def results_dir_for(path_images):
        """Dossier de résultats associé à un dossier d'images.

        .../calib  ->  .../results_calib
        """
        return Path(path_images).resolve().parent / Calibration.RESULTS_FOLDER

    @staticmethod
    def vues_inclinees_for(path_images):
        """Dossier des vues inclinées proposé par défaut : .../calib -> .../Vues_inclinees
        (même emplacement que celui où le module 0 enregistre les vues)."""
        return Path(path_images).resolve().parent / Calibration.DOSSIER_VUES_INCLINEES

    @staticmethod
    def vues_gc_for(path_images):
        """Données GC : dossier « Vues_inclinées » dans le dossier calib (ou à côté), sinon
        calib/Vues_inclinées (pour le message d'erreur)."""
        trouve = _module_pycaso("renommage").dossier_vues_inclinees(path_images)
        return Path(trouve) if trouve else Path(path_images).resolve() / "Vues_inclinées"

    @property
    def mire(self):
        """Paramètres de la mire selon l'origine des données (calibration_vues.MIRES)."""
        return _module_pycaso("calibration_vues").MIRES[self.donnees]

    def renommer_gc(self, appliquer=True):
        """Données GC : trie les vues NNN_L.tif / NNN_R.tif dans video_extenso_left / _right en
        vue_NNN.tif (Pycaso/renommage.py). Renvoie le résumé (texte) ; appliquer=False : simulation."""
        rn = _module_pycaso("renommage")
        if not self.vues_inclinees or not self.vues_inclinees.is_dir():
            return f"Dossier des vues inclinées introuvable : {self.vues_inclinees}"
        plan = rn.plan_renommage(self.vues_inclinees, "vues")
        texte = rn.resume(plan)
        if appliquer and plan["deplacements"]:
            rn.renommer_vues_gc(self.vues_inclinees)
        return texte

    @classmethod
    def paires_vues_inclinees(cls, dossier, left_subfolder="video_extenso_left",
                              right_subfolder="video_extenso_right"):
        """Noms des vues inclinées présentes à gauche ET à droite (appariées par nom de fichier,
        comme stereo_complex.paires_inclinees), et nombre d'images sans partenaire."""
        if not dossier or not Path(dossier).is_dir():
            return [], 0
        ext = (".tif", ".tiff", ".png", ".bmp", ".jpg", ".jpeg")
        noms = [{f.name for f in (Path(dossier) / sous).glob("*") if f.suffix.lower() in ext}
                for sous in (left_subfolder, right_subfolder)]
        return sorted(noms[0] & noms[1]), len(noms[0] ^ noms[1])

    @property
    def results_dir(self):
        return self.results_dir_for(self.path_images)

    @classmethod
    def from_params(cls, params):
        """Construit l'objet à partir du dictionnaire renvoyé par l'interface."""
        keys = ("path_images", "z_list", "show_plot", "date", "vues_inclinees", "methode_coins",
                "rejet_aberrants", "donnees")
        return cls(**{k: params[k] for k in keys if k in params})

    @staticmethod
    def liste_z(z_init, z_final, pas):
        """Hauteurs des plans de z_init à z_final (inclus) par pas (> 0), dans l'ordre des photos.

        ValueError si (z_final − z_init) n'est pas un multiple du pas.
        """
        if not pas > 0:
            raise ValueError("Le pas doit être > 0")
        n = (z_final - z_init) / pas
        if abs(n - round(n)) > 1e-6:
            raise ValueError(f"z_final − z_init ({z_final - z_init:g} mm) n'est pas un multiple du pas ({pas:g} mm)")
        sens = 1 if z_final >= z_init else -1
        z = z_init + sens * pas * np.arange(abs(int(round(n))) + 1)
        return z.astype(int) if np.allclose(z, np.round(z)) else z

    @classmethod
    def fichier_hauteurs(cls, dossier):
        """hauteurs_calibration*.txt dans le dossier des images (ou son parent), sinon None."""
        d = Path(dossier)
        for ou in (d, d.parent):
            if ou.is_dir():
                trouves = sorted(ou.glob("hauteurs_calibration*.txt"))
                if trouves:
                    return trouves[0]
        return None

    @classmethod
    def lire_hauteurs(cls, dossier):
        """Lit hauteurs_calibration.txt : dict ou None s'il n'y en a pas.

        Clés : fichier, date, z_init, pas, z_final, nb_plans, z_table (colonne Z du tableau,
        ou None), mire (ncx, ncy, sqr) ou None. Les valeurs absentes du fichier valent None.
        """
        f = cls.fichier_hauteurs(dossier)
        if f is None:
            return None
        texte = f.read_text(encoding="utf-8", errors="replace")

        def valeur(etiquette, conv=float):
            m = re.search(rf"^{etiquette}[^:\n]*:\s*([-+0-9.,]+)", texte, re.M)
            return conv(m.group(1).replace(",", ".")) if m else None

        date = re.search(r"^Date de calibration\s*:\s*(\S+)", texte, re.M)
        mire = re.search(r"^Mire[^:\n]*:\s*(\d+)\s*x\s*(\d+)[^0-9]+([0-9.,]+)\s*mm", texte, re.M)
        z_table = [float(m.group(1)) for m in
                   re.finditer(r"^\s*\d+\s+([-+0-9.]+)\s+[-+0-9.]+\s+\S+\.tiff?", texte, re.M | re.I)]
        return {"fichier": f,
                "date": date.group(1) if date else None,
                "z_init": valeur("Hauteur de départ"),
                "pas": valeur("Pas"),
                "z_final": valeur("Hauteur finale"),
                "nb_plans": valeur("Nombre de plans", lambda x: int(float(x))),
                "z_table": z_table or None,
                "mire": (int(mire.group(1)), int(mire.group(2)), float(mire.group(3).replace(",", ".")))
                if mire else None}

    def noter_calcul(self, method, pform, iterations):
        """Ajoute « Calcul <date> : <méthode>, degré …» à la fin de hauteurs_calibration.txt."""
        f = self.fichier_hauteurs(self.path_images)
        if f is None:
            return
        detail = {"StereoComplex": f"ordre de Zernike nmax {pform}",
                  "OpenCV": f"{pform} coefficients de distorsion"}.get(
            method, f"degré {pform}, {iterations} itérations")
        if method in self.METHODES_PYCASO:
            detail += f", coins {self.methode_coins}"
            if self.rejet_aberrants and method != "Soloff":
                detail += f", rejet à {self.rejet_aberrants:g} écarts robustes"
        if self.donnees == "GC":
            detail += f", données GC (vues inclinées seules, mire {self.mire['ncx']} × {self.mire['ncy']})"
        if (method in self.METHODES_VUES_INCLINEES or self.donnees == "GC") and self.vues_inclinees:
            n, _ = self.paires_vues_inclinees(self.vues_inclinees, self.left_subfolder,
                                              self.right_subfolder)
            detail += f", {len(n)} vues inclinées ({self.vues_inclinees})"
        with open(f, "a", encoding="utf-8") as fh:
            fh.write(f"Calcul {time.strftime('%Y-%m-%d %H:%M')} : {method}, {detail} "
                     f"-> {self.results_dir}\n")

    def verifier(self, method=None, pform=None):
        """Problèmes bloquants avant la calibration : (erreurs, avertissements), listes de textes.

        Erreurs : dossier ou sous-dossier caméra absent, aucune image, méthode ou degré invalide,
        liste de plans vide. Avertissement : nombre de photos différent du nombre de plans.
        Appelée par l'interface avant de fermer la fenêtre, et au début de run().
        """
        erreurs, avertissements = [], []
        if self.donnees == "GC":
            return self._verifier_gc(method, pform)
        if method is not None and method not in self.METHODS:
            erreurs.append(f"Méthode inconnue : {method}")
        if method == "Soloff" and pform is not None and str(pform) not in \
                ("111", "221", "222", "332", "333", "443", "444", "554", "555"):
            erreurs.append(f"Forme Soloff invalide : {pform}")
        elif method == "OpenCV" and pform is not None and int(pform) not in self.DEGRES_OPENCV:
            erreurs.append(f"OpenCV : coefficients de distorsion parmi {self.DEGRES_OPENCV} (pas {pform})")
        elif pform is not None and int(pform) < 1:
            erreurs.append(f"Degré invalide : {pform}")
        if len(self.z_list) < 2:
            erreurs.append("Il faut au moins deux plans z")
        if not self.path_images.is_dir():
            erreurs.append(f"Dossier des images introuvable : {self.path_images}")
            return erreurs, avertissements
        nb = []
        for sous in (self.left_subfolder, self.right_subfolder):
            d = self.path_images / sous
            if not d.is_dir():
                erreurs.append(f"Sous-dossier introuvable : {d}")
                continue
            n = len([f for f in d.glob("[0-9]*") if f.is_file()])
            if n == 0:
                erreurs.append(f"Aucune image (nom commençant par un chiffre) dans {d}")
            nb.append(n)
        if nb and any(n != len(self.z_list) for n in nb if n):
            avertissements.append(f"{len(self.z_list)} plans pour {' / '.join(map(str, nb))} photos (gauche / droite)")
        if self.vues_inclinees and method in self.METHODES_VUES_INCLINEES:
            if not self.vues_inclinees.is_dir():
                erreurs.append(f"Dossier des vues inclinées introuvable : {self.vues_inclinees}")
            else:
                paires, seules = self.paires_vues_inclinees(self.vues_inclinees, self.left_subfolder,
                                                            self.right_subfolder)
                if not paires:
                    avertissements.append(f"Aucune vue inclinée (paire gauche / droite de même nom) "
                                          f"dans {self.vues_inclinees}")
                if seules:
                    avertissements.append(f"{seules} vue(s) inclinée(s) sans partenaire de l'autre "
                                          "caméra : ignorée(s)")
        return erreurs, avertissements

    def _verifier_gc(self, method, pform):
        """Données GC : pas de plans z ; il faut des vues inclinées (déjà triées, ou au format
        NNN_L.tif / NNN_R.tif, triées au lancement)."""
        erreurs, avertissements = [], []
        if method is not None and method not in self.METHODES_GC:
            erreurs.append(f"Données GC : méthode parmi {', '.join(self.METHODES_GC)} (pas {method})")
        if method == "Soloff" and pform is not None and str(pform) not in \
                ("111", "221", "222", "332", "333", "443", "444", "554", "555"):
            erreurs.append(f"Forme Soloff invalide : {pform}")
        elif method == "OpenCV" and pform is not None and int(pform) not in self.DEGRES_OPENCV:
            erreurs.append(f"OpenCV : coefficients de distorsion parmi {self.DEGRES_OPENCV} (pas {pform})")
        elif pform is not None and method != "Soloff" and int(pform) < 1:
            erreurs.append(f"Degré invalide : {pform}")
        if not self.vues_inclinees or not self.vues_inclinees.is_dir():
            erreurs.append(f"Dossier des vues inclinées introuvable : {self.vues_inclinees}")
            return erreurs, avertissements
        rn = _module_pycaso("renommage")
        plan = rn.plan_renommage(self.vues_inclinees, "vues")
        if plan["conflits"]:
            erreurs.append("Renommage impossible (fichiers déjà présents) : "
                           + ", ".join(map(str, plan["conflits"][:5])))
        paires, seules = self.paires_vues_inclinees(self.vues_inclinees, self.left_subfolder,
                                                    self.right_subfolder)
        n = len(paires) + len(plan["deplacements"]) // 2
        if n == 0:
            erreurs.append(f"Aucune paire de vues (NNN_L.tif / NNN_R.tif ou video_extenso_left / _right) "
                           f"dans {self.vues_inclinees}")
        elif n < 6:
            erreurs.append(f"{n} paire(s) de vues : il en faut au moins 6")
        if plan["sans_paire"] or seules:
            avertissements.append(f"{len(plan['sans_paire']) + seules} vue(s) sans partenaire de l'autre "
                                  "caméra : ignorée(s)")
        return erreurs, avertissements

    # ----- préparation des données -----

    def move_metadata(self):
        """Déplace les metadata.csv des sous-dossiers caméra vers path_images.

        video_extenso_left/metadata.csv  ->  metadata_left.csv
        video_extenso_right/metadata.csv ->  metadata_right.csv
        """
        moved = 0
        for sub in self.path_images.iterdir():
            meta = sub / "metadata.csv"
            if sub.is_dir() and meta.exists():
                side = sub.name.split("_")[-1]
                meta.replace(self.path_images / f"metadata_{side}.csv")
                print(f"metadata déplacé depuis {sub.name}")
                moved += 1
        if not moved:
            print("Aucun fichier metadata.csv à déplacer")

    # ----- point d'entrée unique -----

    def run(self, method, pform, iterations):
        """Lance la méthode choisie ('StereoComplex', 'OpenCV', 'Lagrange', 'Soloff' ou 'Zernike').
        Pour StereoComplex, pform est l'ordre de Zernike nmax ; pour OpenCV, le nombre de
        coefficients de distorsion (5, 8, 12 ou 14). Pour ces deux méthodes, iterations est ignoré."""
        erreurs, _ = self.verifier(method, pform)
        if erreurs:
            raise FileNotFoundError("Calibration impossible :\n  " + "\n  ".join(erreurs))
        print(f"\n{self.date}\n#####\n{method} - début de la calibration\n#####")
        if self.donnees == "GC":
            res = self.calibration_gc(method, pform)
            self.noter_calcul(method, pform, iterations)
            return res
        res = {"StereoComplex": self.stereocomplex, "OpenCV": self.opencv, "Lagrange": self.lagrange, "Soloff": self.soloff,
               "Zernike": self.zernike}[method](pform, iterations)
        self.noter_calcul(method, pform, iterations)
        return res

    # ----- méthodes de calibration -----

    def stereocomplex(self, nmax, iterations=None):
        """Calibration StereoComplex : modèle de rayons de la paire de caméras (résultats dans
        results_calib/SC_<nmax>/ : model.json, weights.npz, repere_mire.npz, bilan_calibration.json).
        Les vues inclinées (self.vues_inclinees) s'ajoutent aux plans z pour l'ajustement du modèle.
        iterations n'existe pas pour cette méthode. Retourne le bilan (dictionnaire)."""
        scx = _stereo_complex()
        out = self._prepare(f"SC_{nmax}")
        if self.vues_inclinees:
            print(f"Vues inclinées : {self.vues_inclinees}", flush=True)
        else:
            print("Vues inclinées : non utilisées", flush=True)
        return scx.calibrer(self.path_images, self.z_list, out, nmax=int(nmax),
                            sous_dossiers=(self.left_subfolder, self.right_subfolder),
                            afficher=self.show_plot, vues_inclinees=self.vues_inclinees)

    def opencv(self, degre, iterations=None):
        """Calibration OpenCV : sténopé + distorsion pour chaque caméra, pose dans le repère de Pycaso
        (résultats dans results_calib/CV_<degre>/ : opencv_stereo.npz, bilan_calibration.json).
        degre = nombre de coefficients de distorsion (5, 8, 12 ou 14). Les vues inclinées
        (self.vues_inclinees) s'ajoutent aux plans z. Retourne le bilan (dictionnaire)."""
        cvs = _opencv_stereo()
        out = self._prepare(f"CV_{degre}")
        print(f"Vues inclinées : {self.vues_inclinees or 'non utilisées'}", flush=True)
        return cvs.calibrer(self.path_images, self.z_list, out, degre=int(degre),
                            sous_dossiers=(self.left_subfolder, self.right_subfolder),
                            afficher=self.show_plot, vues_inclinees=self.vues_inclinees)

    def lagrange(self, l_pform, iterations=10):
        """Retourne les constantes de Lagrange (et les sauve en .npy)."""
        out = self._prepare(f"Lpform_{l_pform}")
        self._options_pycaso(out)
        L_constants, _mag = pcs.Lagrange_calibration(
            z_list=self.z_list, Lagrange_pform=l_pform, plotting=False,
            iterations=iterations, **self._cdict(out))
        np.save(out / "L_constants.npy", L_constants)
        self._plot_and_save_3d(out, "Lagrange")
        return L_constants

    def soloff(self, spform, iterations=8):
        """spform parmi 111, 221, 222, 332, 333, 443, 444, 554, 555.
        Retourne (S0, S)."""
        out = self._prepare(f"Spform_{spform}")
        self._options_pycaso(out)
        S0, S, _ = pcs.Soloff_calibration(
            z_list=self.z_list, Soloff_pform=spform, iterations=iterations,
            **self._cdict(out))
        np.save(out / "S_constants0.npy", S0)
        np.save(out / "S_constants.npy", S)
        self._plot_and_save_3d(out, "Soloff")
        return S0, S

    def zernike(self, nZ, iterations=9):
        """Retourne les constantes de Zernike A."""
        out = self._prepare(f"nZ_{nZ}")
        self._options_pycaso(out)
        A, _ = pcs.Zernike_calibration(
            z_list=self.z_list, Zernike_pform=nZ, iterations=iterations,
            plotting=False, **self._cdict(out))
        np.save(out / "A_Zernike.npy", A)
        self._plot_and_save_3d(out, "Zernike")
        return A

    def calibration_gc(self, method, pform):
        """Données GC : calibration sur les vues inclinées seules (Pycaso/calibration_vues.py).
        OpenCV : sténopé + distorsion (results_calib/CV_<degré>/opencv_stereo.npz) ;
        Lagrange / Soloff / Zernike : ajustés sur les coins 3D placés par OpenCV (mêmes fichiers
        de constantes que la calibration par plans z)."""
        cvu = _module_pycaso("calibration_vues")
        print(f"Données GC : mire {self.mire['ncx']} × {self.mire['ncy']} carrés de {self.mire['sqr']} mm "
              f"({self.mire['dico']}) ; vues inclinées : {self.vues_inclinees}", flush=True)
        print(self.renommer_gc(), flush=True)
        sous = (self.left_subfolder, self.right_subfolder)
        if method == "OpenCV":
            bilan, _ = cvu.calibrer_opencv(self.vues_inclinees, self._prepare(f"CV_{pform}"), int(pform),
                                           self.mire, sous_dossiers=sous)
            return bilan
        tag = {"Lagrange": f"Lpform_{pform}", "Soloff": f"Spform_{pform}", "Zernike": f"nZ_{pform}"}[method]
        out = self._prepare(tag)
        res = cvu.calibrer_pycaso(method, pform, self.vues_inclinees, out, self.mire,
                                  rejet_aberrants=self.rejet_aberrants, sous_dossiers=sous)
        import json                     # coins.json : repère direct (lu par comparer_calibrations)
        (out / self.FICHIER_COINS).write_text(json.dumps(
            {"methode_coins": "opencv_vues_GC", "rejet_aberrants": self.rejet_aberrants,
             "repere_miroir": False}, indent=1), encoding="utf-8")
        self._plot_and_save_3d(out, method)
        return res

    # ----- helpers internes -----

    def _prepare(self, tag):
        out = self.results_dir / tag
        out.mkdir(parents=True, exist_ok=True)
        return out

    def _options_pycaso(self, out):
        """Transmet la méthode des coins et le rejet des aberrants à Pycaso, et les note dans
        <calibration>/coins.json (lu par la comparaison : repère en miroir avec « hessienne »)."""
        import json
        pcs.data.METHODE_COINS = self.methode_coins
        pcs.REJET_ABERRANTS = self.rejet_aberrants
        print(f"Coins de la mire : {self.methode_coins}"
              + (f" ; rejet des aberrants à {self.rejet_aberrants:g} écarts robustes (Lagrange, Zernike)"
                 if self.rejet_aberrants else ""), flush=True)
        (out / self.FICHIER_COINS).write_text(json.dumps(
            {"methode_coins": self.methode_coins, "rejet_aberrants": self.rejet_aberrants,
             "repere_miroir": self.methode_coins == "hessienne"}, indent=1), encoding="utf-8")

    def _cdict(self, out):
        """Dictionnaire attendu par les fonctions de calibration Pycaso."""
        return {
            "cam1_folder": str(self.path_images / self.left_subfolder),
            "cam2_folder": str(self.path_images / self.right_subfolder),
            "name": "calibration",
            "saving_folder": str(out) + "/",
            "ncx": self.NCX, "ncy": self.NCY, "sqr": self.SQR,
        }


    def _plot_and_save_3d(self, out, method_name):
        """Trace les coordonnées 3D calculées par Pycaso et sauve la figure."""
        coord_dir = out / "3D_coordinates"
        target = coord_dir / f"3D_coordinates_{method_name}.npy"
        if not target.exists():
            found = sorted(coord_dir.glob("*.npy"))
            if not found:
                print(f"Aucune coordonnée 3D trouvée dans {coord_dir}")
                return None
            target = found[0]
        print(f"\nChargement des coordonnées 3D : {target}\n")
        coord = np.load(target)

        ax = plt.figure().add_subplot(111, projection="3d")
        ax.scatter(coord[0], coord[1], coord[2])
        ax.set_xlabel("X"); ax.set_ylabel("Y"); ax.set_zlabel("Z")
        ax.set_title(f"{method_name} - {self.date}")
        plt.savefig(coord_dir / f"Coord3D_{method_name}")
        if self.show_plot:
            plt.show()
        else:
            plt.close()
        return coord