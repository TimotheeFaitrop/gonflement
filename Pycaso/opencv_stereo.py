"""Calibration et reconstruction 3D avec OpenCV (modèle sténopé + distorsion), à comparer à
StereoComplex et à Pycaso.

  calibrer(...)    images de la mire (balayage en Z) -> <results_calib>/CV_<n>/
                     opencv_stereo.npz          caméras (K, distorsion, pose dans le repère de Pycaso)
                     bilan_calibration.json     erreurs mesurées sur les plans de la calibration
  ModeleOpenCV(d)  relit ce dossier ; triangulation(L, R) -> (x, y, z), même usage que
                   stereo_complex.Modele3D.

Principe
--------
1. Détection des coins ChArUco sur chaque image (mêmes réglages que Pycaso : DICT_6X6_250,
   adaptiveThreshWinSizeMax = 300, mire 12 × 12 carrés de 7,5 mm, marqueurs d'un demi-carré).
2. Première estimation de chaque caméra (cv2.calibrateCamera) avec chaque plan comme une vue plane.
3. Les coins de TOUS les plans z sont réunis en une seule « mire 3D » dont les coordonnées sont
   connues dans le repère de Pycaso : X = (ncx − 1 − j)·carré, Y = (i + 1)·carré, Z = hauteur du plan.
   Chaque caméra est recalibrée avec cette mire 3D (plus les vues inclinées éventuelles) : sa pose
   est alors directement exprimée dans le repère de Pycaso, comme pour les autres méthodes.
4. Triangulation : rayons des deux caméras (cv2.undistortPoints + cv2.triangulatePoints).

Le repère de Pycaso peut être l'image en miroir du repère physique (X compté à l'envers des
colonnes) : une caméra réelle ne peut pas voir une mire 3D en miroir. Les deux cas sont essayés
(Z tel quel ou Z changé de signe) et celui qui reprojette le mieux est gardé (« signe_z »).

degré (pform) = nombre de coefficients de distorsion :
   5  -> k1 k2 p1 p2 k3 (modèle standard d'OpenCV)
   8  -> + k4 k5 k6 (CALIB_RATIONAL_MODEL)
   12 -> + s1..s4 (CALIB_THIN_PRISM_MODEL)
   14 -> + τx τy (CALIB_TILTED_MODEL)
"""

import json
import re
from pathlib import Path

import cv2
import numpy as np

NCX, NCY, SQR = 12, 12, 7.5            # mire ChArUco (comme Pycaso/calibration_class.py)
EXT_IMAGES = (".tif", ".tiff", ".png", ".bmp", ".jpg", ".jpeg")
FICHIER_MODELE = "opencv_stereo.npz"
FICHIER_BILAN = "bilan_calibration.json"
DEGRES = (5, 8, 12, 14)
MIN_COINS = 10                          # coins minimum pour garder une vue
NETTOYER_COINS = True                   # coins aberrants remplacés par le modèle de rayons 2D
                                        # (Pycaso/coins_ray2d.py) avant la calibration


def nettoyer(coins, det, taille):
    """{numéro: (colonne, ligne)} -> mêmes coins, les aberrants remplacés par le modèle de rayons 2D
    (Pycaso/coins_ray2d.py). Les coins manquants ne sont pas ajoutés."""
    if not coins:
        return coins
    try:
        from Pycaso import coins_ray2d
    except ImportError:
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "Pycaso"))
        import coins_ray2d
    ids = sorted(coins)
    ech = np.asarray(det.board.getChessboardCorners(), float)[:, :2]
    tout, _, _ = coins_ray2d.nettoyer_et_completer(ech, ids, np.array([coins[i] for i in ids]),
                                                   taille, det.sqr)
    return {i: tout[i] for i in ids if np.isfinite(tout[i]).all()}


def drapeaux(degre):
    """Options de cv2.calibrateCamera pour un nombre de coefficients de distorsion."""
    degre = int(degre)
    if degre not in DEGRES:
        raise ValueError(f"OpenCV : nombre de coefficients de distorsion parmi {DEGRES} (pas {degre})")
    f = 0
    if degre >= 8:
        f |= cv2.CALIB_RATIONAL_MODEL
    if degre >= 12:
        f |= cv2.CALIB_THIN_PRISM_MODEL
    if degre >= 14:
        f |= cv2.CALIB_TILTED_MODEL
    return f


# ---------------------------------------------------------------- mire et images

def _cle_nom(p):
    """Tri naturel : 2.tiff avant 10.tiff."""
    m = re.match(r"\d+", p.name)
    return (int(m.group()) if m else 10 ** 12, p.name)


def _images_dossier(d):
    d = Path(d)
    return sorted((p for p in d.glob("*") if p.suffix.lower() in EXT_IMAGES), key=_cle_nom) \
        if d.is_dir() else []


class DetecteurCharuco:
    """Détection des coins ChArUco, compatible avec l'ancienne (< 4.7) et la nouvelle API d'OpenCV.

    Par défaut la mire de la halle CISIT (12 × 12 carrés de 7,5 mm, DICT_6X6_250, marqueurs d'un
    demi-carré) ; dico et marqueur (côté du marqueur / côté du carré) permettent une autre mire
    (mire GC : 11 × 8, DICT_4X4_50, marqueur 0,75).
    """

    def __init__(self, legacy=True, ncx=NCX, ncy=NCY, sqr=SQR, dico="DICT_6X6_250", marqueur=0.5):
        self.ncx, self.ncy, self.sqr = ncx, ncy, sqr
        aruco = cv2.aruco
        self.nouvelle_api = hasattr(aruco, "CharucoDetector")
        if self.nouvelle_api:
            self.dico = aruco.getPredefinedDictionary(getattr(aruco, dico))
            self.params = aruco.DetectorParameters()
            self.params.adaptiveThreshWinSizeMax = 300
            self.board = aruco.CharucoBoard((ncx, ncy), sqr, sqr * marqueur, self.dico)
            if hasattr(self.board, "setLegacyPattern"):
                self.board.setLegacyPattern(bool(legacy))
            self.det = aruco.CharucoDetector(self.board, detectorParams=self.params)
        else:                               # OpenCV ≤ 4.6 : mire toujours au format « ancien »
            self.dico = aruco.Dictionary_get(getattr(aruco, dico))
            self.params = aruco.DetectorParameters_create()
            self.params.adaptiveThreshWinSizeMax = 300
            self.board = aruco.CharucoBoard_create(ncx, ncy, sqr, sqr * marqueur, self.dico)

    def coins(self, image):
        """{numéro de coin : (colonne, ligne)} d'une image (chemin ou tableau)."""
        img = cv2.imread(str(image), cv2.IMREAD_GRAYSCALE) if not isinstance(image, np.ndarray) else image
        if img is None:
            raise FileNotFoundError(f"Image illisible : {image}")
        if img.dtype != np.uint8:           # tiff 16 bits -> 8 bits pour la détection
            img = cv2.normalize(img, None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8)
        if self.nouvelle_api:
            xy, ids, _, _ = self.det.detectBoard(img)
        else:
            mc, mi, _ = cv2.aruco.detectMarkers(img, self.dico, parameters=self.params)
            if mi is None or len(mi) == 0:
                return {}
            _, xy, ids = cv2.aruco.interpolateCornersCharuco(mc, mi, img, self.board)
        if ids is None or xy is None or len(ids) == 0:
            return {}
        xy = np.asarray(xy, float).reshape(-1, 2)
        return {int(k): xy[n] for n, k in enumerate(np.asarray(ids).ravel())}

    def coord_mire(self, ids):
        """Coordonnées (mm) des coins dans le plan de la mire, z = 0 (repère propre de la mire)."""
        ids = np.asarray(ids, int).ravel()
        i, j = ids // (self.ncx - 1), ids % (self.ncx - 1)
        return np.column_stack([(j + 1) * self.sqr, (i + 1) * self.sqr, np.zeros(len(ids))])


def coord_reference(ids, ncx=NCX, sqr=SQR):
    """X, Y (mm) de chaque coin dans le repère de Pycaso (comme stereo_complex.coord_reference)."""
    ids = np.asarray(ids, int).ravel()
    i, j = ids // (ncx - 1), ids % (ncx - 1)
    return np.column_stack([(ncx - (j + 1)) * sqr, (i + 1) * sqr])


def format_mire(images, n_test=6):
    """True si la mire est au format « ancien » (legacy) : celui qui donne le plus de coins."""
    if not hasattr(cv2.aruco, "CharucoDetector"):
        return True
    pas = max(1, len(images) // n_test)
    scores = {leg: sum(len(DetecteurCharuco(leg).coins(im)) for im in images[::pas][:n_test])
              for leg in (True, False)}
    print(f"Format de la mire : ancien (legacy) {scores[True]} coins, nouveau {scores[False]} coins",
          flush=True)
    return scores[True] >= scores[False]


# ---------------------------------------------------------------- calibration

def _calibrer_camera(vues_obj, vues_img, taille, flags, K=None, d=None):
    """cv2.calibrateCamera ; renvoie (rms, K, d, rvecs, tvecs)."""
    critere = (cv2.TERM_CRITERIA_COUNT + cv2.TERM_CRITERIA_EPS, 200, 1e-12)
    if K is not None:
        flags |= cv2.CALIB_USE_INTRINSIC_GUESS
    obj = [np.ascontiguousarray(o, np.float32).reshape(-1, 1, 3) for o in vues_obj]
    img = [np.ascontiguousarray(p, np.float32).reshape(-1, 1, 2) for p in vues_img]
    rms, K, d, rv, tv = cv2.calibrateCamera(obj, img, taille, K, d, flags=flags, criteria=critere)
    return rms, K, d, rv, tv


class _Camera:
    """Une caméra calibrée : K, distorsion, pose (R, t) dans le repère de Pycaso (Z multiplié par signe_z)."""

    def __init__(self, K, d, R, t):
        self.K, self.d = np.asarray(K, float), np.asarray(d, float).ravel()
        self.R, self.t = np.asarray(R, float), np.asarray(t, float).reshape(3)

    def normalises(self, px):
        """Pixels (n, 2) -> coordonnées normalisées sans distorsion (n, 2)."""
        p = np.ascontiguousarray(px, np.float64).reshape(-1, 1, 2)
        return cv2.undistortPoints(p, self.K, self.d).reshape(-1, 2)

    def projeter(self, P):
        rv, _ = cv2.Rodrigues(self.R)
        uv, _ = cv2.projectPoints(np.ascontiguousarray(P, np.float64).reshape(-1, 1, 3), rv, self.t,
                                  self.K, self.d)
        return uv.reshape(-1, 2)


def _trianguler(camg, camd, signe_z, L, R):
    """Points 3D (n, 3) dans le repère de Pycaso, et distance (mm) entre les deux rayons."""
    ng, nd = camg.normalises(L), camd.normalises(R)
    P1 = np.c_[camg.R, camg.t]
    P2 = np.c_[camd.R, camd.t]
    X = cv2.triangulatePoints(P1, P2, ng.T.astype(np.float64), nd.T.astype(np.float64))
    X = (X[:3] / X[3]).T
    # écart entre les rayons : centres optiques et directions dans le repère monde
    ecart = np.empty(len(X))
    for cam, n, k in ((camg, ng, 0), (camd, nd, 1)):
        c = -cam.R.T @ cam.t
        u = (cam.R.T @ np.c_[n, np.ones(len(n))].T).T
        u /= np.linalg.norm(u, axis=1, keepdims=True)
        if k == 0:
            c0, u0 = c, u
        else:
            w = np.cross(u0, u)
            nw = np.linalg.norm(w, axis=1)
            ecart = np.abs(((c - c0) * w).sum(1)) / np.where(nw > 0, nw, np.nan)
    X[:, 2] *= signe_z
    return X, ecart


def calibrer(path_images, z_list, dossier_sortie, degre=5, legacy=None, figures=True,
             sous_dossiers=None, afficher=False, vues_inclinees=None):
    """Calibre la paire de caméras avec OpenCV à partir des images de la mire (balayage en Z).

    Mêmes arguments que stereo_complex.calibrer (degre = nombre de coefficients de distorsion).
    Renvoie le dictionnaire du bilan (écrit aussi dans bilan_calibration.json).
    """
    sg, sd = sous_dossiers or ("video_extenso_left", "video_extenso_right")
    gauches, droites = _images_dossier(Path(path_images) / sg), _images_dossier(Path(path_images) / sd)
    z_list = np.asarray(z_list, float)
    if not (len(gauches) == len(droites) == len(z_list)):
        raise ValueError(f"{len(gauches)} images à gauche, {len(droites)} à droite, {len(z_list)} "
                         "plans : il en faut autant (l'image n correspond à la hauteur n)")
    if len(z_list) < 3:
        raise ValueError("Il faut au moins 3 plans")
    flags = drapeaux(degre)
    if legacy is None:
        legacy = format_mire(gauches + droites)
    det = DetecteurCharuco(legacy)
    dossier_sortie = Path(dossier_sortie)
    dossier_sortie.mkdir(parents=True, exist_ok=True)
    taille = cv2.imread(str(gauches[0]), cv2.IMREAD_UNCHANGED).shape[:2][::-1]      # (largeur, hauteur)

    print(f"OpenCV : détection des coins sur {len(z_list)} plans...", flush=True)
    coins = [(det.coins(g), det.coins(d)) for g, d in zip(gauches, droites)]
    if NETTOYER_COINS:
        coins = [(nettoyer(cg, det, taille), nettoyer(cd, det, taille)) for cg, cd in coins]
    utilises = [k for k, (cg, cd) in enumerate(coins) if len(set(cg) & set(cd)) >= MIN_COINS]
    ecartes = [k + 1 for k in range(len(z_list)) if k not in utilises]
    print(f"Plans utilisés : {len(utilises)} sur {len(z_list)}"
          + (f" ; écartés (moins de {MIN_COINS} coins communs) : plans n° {ecartes}" if ecartes else ""),
          flush=True)
    if len(utilises) < 3:
        raise RuntimeError("Moins de 3 plans exploitables : mire mal détectée ?")

    # vues inclinées (sans hauteur connue) : vues planes supplémentaires pour chaque caméra
    inclines = []
    if vues_inclinees:
        try:
            from stereo_complex import paires_inclinees
        except ImportError:
            from interface_gonflement.stereo_complex import paires_inclinees
        for g, d in paires_inclinees(vues_inclinees, sg, sd):
            cg, cd = det.coins(g), det.coins(d)
            inclines.append((nettoyer(cg, det, taille), nettoyer(cd, det, taille)) if NETTOYER_COINS
                            else (cg, cd))
        print(f"Vues inclinées : {len(inclines)}", flush=True)

    # mire 3D : coins communs de tous les plans, coordonnées connues dans le repère de Pycaso
    ids3d = {0: [], 1: []}
    obj3d, img3d, plan = {0: [], 1: []}, {0: [], 1: []}, {0: [], 1: []}
    for k in utilises:
        for c in (0, 1):
            ck = coins[k][c]
            ids = sorted(ck)
            if len(ids) < MIN_COINS:
                continue
            obj3d[c].append(np.column_stack([coord_reference(ids), np.full(len(ids), z_list[k])]))
            img3d[c].append(np.array([ck[i] for i in ids]))
            plan[c] += [k] * len(ids)
            ids3d[c] += ids
    for c in (0, 1):
        obj3d[c], img3d[c], plan[c] = np.vstack(obj3d[c]), np.vstack(img3d[c]), np.asarray(plan[c])

    cams, rms_cam = [], []
    for c, nom in ((0, "gauche"), (1, "droite")):
        # 1) estimation initiale : chaque plan (et vue inclinée) comme une vue plane
        def vues(sources):
            vo, vi = [], []
            for src in sources:
                ck = src[c]
                if len(ck) >= MIN_COINS:
                    ids = sorted(ck)
                    vo.append(det.coord_mire(ids))
                    vi.append(np.array([ck[i] for i in ids]))
            return vo, vi
        vo_p, vi_p = vues([coins[k] for k in utilises])
        vues_incl, img_incl = vues(inclines)
        _, K0, d0, _, _ = _calibrer_camera(vo_p + vues_incl, vi_p + img_incl, taille, flags)
        # 2) mire 3D (repère de Pycaso) + vues inclinées ; deux orientations de Z essayées
        meilleur = None
        for signe in (1.0, -1.0):
            o = obj3d[c] * np.array([1.0, 1.0, signe])
            try:
                rms, K, d, rv, tv = _calibrer_camera([o] + vues_incl, [img3d[c]] + img_incl, taille,
                                                     flags, K0.copy(), d0.copy())
            except cv2.error:
                continue
            R = cv2.Rodrigues(rv[0])[0]
            # le mauvais signe reprojette aussi bien, mais avec la mire derrière la caméra
            devant = np.mean((o @ R.T + tv[0].ravel())[:, 2] > 0)
            cle = (devant < 0.5, rms)
            if meilleur is None or cle < meilleur[0]:
                meilleur = (cle, K, d, R, tv[0], signe)
        if meilleur is None:
            raise RuntimeError(f"Calibration de la caméra {nom} impossible")
        (_, rms), K, d, R, t, signe = meilleur
        print(f"Caméra {nom} : erreur de reprojection {rms:.3f} px, focale {K[0, 0]:.0f} px, "
              f"signe de Z {signe:+.0f}", flush=True)
        cams.append((_Camera(K, d, R, t), signe))
        rms_cam.append(float(rms))
    if cams[0][1] != cams[1][1]:
        raise RuntimeError("Les deux caméras ne donnent pas la même orientation de Z : mire mal détectée ?")
    camg, camd, signe_z = cams[0][0], cams[1][0], cams[0][1]

    # bilan : coins triangulés sur chaque plan comparés à leurs coordonnées connues
    P, T, pl, sk = [], [], [], []
    for k in utilises:
        cg, cd = coins[k]
        communs = sorted(set(cg) & set(cd))
        X, e = _trianguler(camg, camd, signe_z, np.array([cg[i] for i in communs]),
                           np.array([cd[i] for i in communs]))
        P.append(X)
        T.append(np.column_stack([coord_reference(communs), np.full(len(communs), z_list[k])]))
        pl += [k] * len(communs)
        sk.append(e)
    P, T, pl, sk = np.vstack(P), np.vstack(T), np.asarray(pl), np.concatenate(sk)
    ecart = T - P
    par_plan = {int(k): {"z_mm": float(z_list[k]), "ecart_z_moyen_mm": float(ecart[pl == k, 2].mean()),
                         "rms_xyz_mm": float(np.sqrt((ecart[pl == k] ** 2).sum(1).mean()))}
                for k in np.unique(pl)}
    bilan = {
        "methode": "OpenCV", "coefficients_distorsion": int(degre),
        "format_mire": "legacy" if legacy else "nouveau",
        "plans": len(z_list), "plans_utilises": len(utilises), "plans_ecartes": ecartes,
        "vues_inclinees": len(inclines),
        "image_largeur_px": int(taille[0]), "image_hauteur_px": int(taille[1]),
        "reprojection_rms_px": rms_cam, "signe_z": signe_z,
        "skew_rms_mm": float(np.sqrt(np.nanmean(sk ** 2))),
        "rms_x_mm": float(np.sqrt((ecart[:, 0] ** 2).mean())),
        "rms_y_mm": float(np.sqrt((ecart[:, 1] ** 2).mean())),
        "rms_z_mm": float(np.sqrt((ecart[:, 2] ** 2).mean())),
        "rms_xyz_mm": float(np.sqrt((ecart ** 2).sum(1).mean())),
        "par_plan": par_plan,
    }
    np.savez(dossier_sortie / FICHIER_MODELE,
             K1=camg.K, d1=camg.d, R1=camg.R, t1=camg.t, K2=camd.K, d2=camd.d, R2=camd.R, t2=camd.t,
             signe_z=signe_z, degre=int(degre), z_list=z_list, largeur=int(taille[0]), hauteur=int(taille[1]))
    (dossier_sortie / FICHIER_BILAN).write_text(json.dumps(bilan, indent=2, ensure_ascii=False),
                                                encoding="utf-8")
    print(f"Écart avec la mire connue, sur {len(P)} coins : X {bilan['rms_x_mm']:.4f}, "
          f"Y {bilan['rms_y_mm']:.4f}, Z {bilan['rms_z_mm']:.4f} mm (RMS) ; "
          f"écart des rayons {bilan['skew_rms_mm']:.4f} mm", flush=True)
    if figures:
        _figures(dossier_sortie, P, ecart, pl, z_list, afficher)
    return bilan


def _figures(dossier, points, ecart, plan, z_list, afficher=False):
    """Nuage 3D des coins reconstruits et erreur par plan."""
    import matplotlib.pyplot as plt
    ax = plt.figure().add_subplot(111, projection="3d")
    ax.scatter(points[:, 0], points[:, 1], points[:, 2], s=4, c=points[:, 2])
    ax.set_xlabel("X"), ax.set_ylabel("Y"), ax.set_zlabel("Z")
    ax.set_title("OpenCV - coins de la mire reconstruits")
    plt.savefig(dossier / "Coord3D_OpenCV.png")
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 4))
    k = np.unique(plan)
    a1.plot([z_list[i] for i in k], [ecart[plan == i, 2].mean() for i in k], "o-")
    a1.set_xlabel("Z du plan (mm)"), a1.set_ylabel("écart Z moyen (mm)")
    a1.set_title("Erreur en Z par plan")
    a2.hist(np.sqrt((ecart ** 2).sum(1)), bins=40)
    a2.set_xlabel("écart 3D (mm)"), a2.set_ylabel("coins")
    a2.set_title("Distribution de l'erreur")
    fig.tight_layout()
    plt.savefig(dossier / "Erreur_OpenCV.png")
    if afficher:
        plt.show()
    plt.close("all")


# ---------------------------------------------------------------- reconstruction

class ModeleOpenCV:
    """Modèle calibré : triangulation (colonne, ligne) -> (x, y, z) dans le repère de Pycaso."""

    def __init__(self, chemin):
        """chemin : le dossier CV_<n> ou son opencv_stereo.npz."""
        d = Path(chemin)
        f = d if d.is_file() else d / FICHIER_MODELE
        if not f.is_file():
            raise FileNotFoundError(f"{f} introuvable : refaire la calibration OpenCV")
        r = np.load(f)
        self.dossier = f.parent
        self.camg = _Camera(r["K1"], r["d1"], r["R1"], r["t1"])
        self.camd = _Camera(r["K2"], r["d2"], r["R2"], r["t2"])
        self.signe_z = float(r["signe_z"])
        self.largeur, self.hauteur = int(r["largeur"]), int(r["hauteur"])

    @property
    def dims(self):
        return [self.hauteur, self.largeur, self.hauteur, self.largeur]

    def ecarts(self, L, R):
        """Distance (mm) entre le rayon gauche et le rayon droit de chaque paire de pixels."""
        L, R = np.asarray(L, float).reshape(-1, 2), np.asarray(R, float).reshape(-1, 2)
        e = np.full(len(L), np.nan)
        ok = np.isfinite(L).all(1) & np.isfinite(R).all(1)
        if ok.any():
            e[ok] = _trianguler(self.camg, self.camd, self.signe_z, L[ok], R[ok])[1]
        return e

    def triangulation(self, L, R, ecart_max_mm=None):
        """Points 3D (3, n) pour les pixels L (gauche) et R (droite), tableaux (n, 2) en (colonne, ligne)."""
        L, R = np.asarray(L, float).reshape(-1, 2), np.asarray(R, float).reshape(-1, 2)
        ok = np.isfinite(L).all(1) & np.isfinite(R).all(1)
        p = np.full((len(L), 3), np.nan)
        ecart = np.full(len(L), np.nan)
        if ok.any():
            p[ok], ecart[ok] = _trianguler(self.camg, self.camd, self.signe_z, L[ok], R[ok])
        if ecart_max_mm is not None:
            p[ecart > ecart_max_mm] = np.nan
        return p.T

    __call__ = triangulation


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Calibration OpenCV d'un dossier d'images de mire")
    ap.add_argument("dossier_images", help="dossier avec video_extenso_left et video_extenso_right")
    ap.add_argument("z_depart", type=float)
    ap.add_argument("z_fin", type=float)
    ap.add_argument("pas", type=float)
    ap.add_argument("--degre", type=int, default=5, choices=DEGRES)
    a = ap.parse_args()
    n = int(round(abs(a.z_fin - a.z_depart) / a.pas)) + 1
    z = a.z_depart + (1 if a.z_fin >= a.z_depart else -1) * a.pas * np.arange(n)
    sortie = Path(a.dossier_images).resolve().parent / "results_calib" / f"CV_{a.degre}"
    calibrer(a.dossier_images, z, sortie, degre=a.degre)
    print(f"Modèle enregistré dans {sortie}")