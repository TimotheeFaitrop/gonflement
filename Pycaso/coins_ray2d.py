"""Coins de la mire ChArUco avec un modèle de rayons 2D (« Ray2D »).

Principe (proche de stereocomplex.refine_charuco_corners « rayfield_tps_robust ») : sur chaque
image, on ajuste UNE transformation lisse « plan de la mire -> pixels »

    pixel(X, Y) = homographie(X, Y) + champ résiduel lisse(X, Y)

  - l'homographie (RANSAC) décrit la perspective ;
  - le champ résiduel est projeté sur une base de polynômes de Zernike (ordre 6, 28 modes) sur le
    disque de la mire : il absorbe la distorsion de l'objectif, qui varie lentement dans l'image,
    mais ne peut pas suivre un coin isolé qui s'écarte (bruit, reflet) ;
  - l'ajustement est robuste (pondération de Huber, plusieurs passes).

Différence avec StereoComplex : le champ est ajusté sur les coins ChArUco détectés (points-selles,
localisés au ~1/20 de pixel) et pas sur les coins des marqueurs ArUco (moins précis : ~0,4 px sur
des images simulées). Il sert ensuite à deux choses :

  1. ÉLIMINER LES COINS BRUITÉS : un coin détecté qui s'écarte du champ lisse de plus de
     SEUIL_SIGMA écarts robustes (et d'au moins SEUIL_MIN_PX) est aberrant. L'écart est mesuré
     « leave-one-out » (au modèle ajusté sans ce coin), pour que le coin ne masque pas son propre
     défaut (reflet, poussière,
     flou local) ; il est remplacé par la valeur du champ, ajusté sans lui.
  2. DÉBLOQUER LES COINS MANQUANTS : un coin que la détection n'a pas trouvé est lu sur le champ,
     s'il a des coins détectés autour de lui (pas d'extrapolation loin des données) et s'il est
     dans l'image. Un plan dont le premier coin manquait n'est plus rejeté par Pycaso.

Les coins détectés et cohérents gardent leur position mesurée (le lissage ne les déplace pas).
"""
import cv2
import numpy as np

NMAX_ZERNIKE = 6         # ordre radial maximal de la base de Zernike (28 modes)
HUBER_C = 1.0            # seuil de Huber (px)
ITERATIONS = 5           # passes de repondération
RANSAC_PX = 3.0          # seuil RANSAC de l'homographie (px)
SEUIL_SIGMA = 5.0        # coin aberrant : écart au champ > SEUIL_SIGMA × écart robuste ...
SEUIL_MIN_PX = 0.3       # ... et > SEUIL_MIN_PX pixels
VOISINS_MIN = 3          # coin manquant : au moins 3 coins détectés à moins de RAYON_CARRES carrés
RAYON_CARRES = 2.5
MARGE_IMAGE_PX = 5       # coin prédit trop près du bord de l'image -> NaN
MIN_COINS = 40           # en dessous : pas de modèle (on garde la détection brute)


def _modes(nmax):
    return [(n, m) for n in range(nmax + 1) for m in range(-n, n + 1, 2)]


def _zernike(rho, theta, nmax):
    """Matrice (points, modes) des polynômes de Zernike sur le disque unité."""
    from math import factorial
    cols = []
    for n, m in _modes(nmax):
        a = abs(m)
        R = sum((-1) ** k * factorial(n - k) / (factorial(k) * factorial((n + a) // 2 - k)
                                                 * factorial((n - a) // 2 - k)) * rho ** (n - 2 * k)
                for k in range((n - a) // 2 + 1))
        cols.append(R * (np.cos(a * theta) if m >= 0 else np.sin(a * theta)))
    return np.column_stack(cols)


def _homographie(H, pts):
    ph = np.c_[pts, np.ones(len(pts))] @ H.T
    return ph[:, :2] / ph[:, 2:3]


class ChampRayons2D:
    """Transformation lisse et robuste plan de la mire (mm) -> image (px) :
    homographie + résidu projeté sur une base de Zernike (ordre nmax), pondération de Huber."""

    def __init__(self, obj_xy, img_uv, nmax=NMAX_ZERNIKE, huber_c=HUBER_C, iterations=ITERATIONS,
                 exclus=None, centre=None, rayon=None):
        obj_xy, img_uv = np.asarray(obj_xy, float), np.asarray(img_uv, float)
        garde = np.ones(len(obj_xy), bool) if exclus is None else ~np.asarray(exclus, bool)
        self.H, _ = cv2.findHomography(obj_xy[garde], img_uv[garde], cv2.RANSAC, RANSAC_PX)
        if self.H is None:
            self.H, _ = cv2.findHomography(obj_xy[garde], img_uv[garde], 0)
        self.centre = obj_xy.mean(0) if centre is None else np.asarray(centre, float)
        self.rayon = (np.linalg.norm(obj_xy - self.centre, axis=1).max() * 1.05) if rayon is None else rayon
        # pas plus de modes que de points / 3
        while len(_modes(nmax)) * 3 > garde.sum() and nmax > 1:
            nmax -= 1
        self.nmax = nmax
        residu = img_uv - _homographie(self.H, obj_xy)
        A = self._base(obj_xy)
        w = garde.astype(float)
        for _ in range(max(1, iterations)):
            sw = np.sqrt(w)[:, None]
            self.coef = np.linalg.lstsq(A * sw, residu * sw, rcond=None)[0]
            e = np.linalg.norm(residu - A @ self.coef, axis=1)
            w = np.where(garde, np.where(e <= huber_c, 1.0, huber_c / np.maximum(e, 1e-12)), 0.0)
        self.poids = w
        # résidus « leave-one-out » : écart de chaque point au modèle ajusté sans lui
        sw = np.sqrt(np.maximum(w, 1e-12))[:, None]
        Aw = A * sw
        h = np.einsum("ij,ji->i", Aw, np.linalg.pinv(Aw))           # levier de chaque point
        e = np.linalg.norm(residu - A @ self.coef, axis=1)
        self.ecart_loo = e / np.maximum(1 - h, 1e-3)

    def _base(self, q):
        d = (np.asarray(q, float) - self.centre) / self.rayon
        return _zernike(np.hypot(d[:, 0], d[:, 1]), np.arctan2(d[:, 1], d[:, 0]), self.nmax)

    def __call__(self, q):
        q = np.asarray(q, float).reshape(-1, 2)
        return _homographie(self.H, q) + self._base(q) @ self.coef


def nettoyer_et_completer(echiquier, ids, uv, taille_image, carre, verbose=False):
    """Coins détectés (ids, uv) -> tous les coins (nombre de coins, 2), NaN là où rien n'est prédit.

    echiquier : (N, 2) coordonnées des coins dans le plan de la mire
    Renvoie (coins, nombre de coins aberrants remplacés, nombre de coins manquants ajoutés).
    """
    N = len(echiquier)
    out = np.full((N, 2), np.nan)
    ids = np.asarray(ids, int).ravel()
    uv = np.asarray(uv, float).reshape(-1, 2)
    out[ids] = uv
    if len(ids) < MIN_COINS:
        return out, 0, 0
    obj = echiquier[ids]

    # 1. coins aberrants : écart au champ ajusté sur tous les coins détectés
    centre = echiquier.mean(0)
    rayon = np.linalg.norm(echiquier - centre, axis=1).max() * 1.05   # disque : toute la mire
    champ = ChampRayons2D(obj, uv, centre=centre, rayon=rayon)
    e = champ.ecart_loo
    sigma = 1.4826 * np.median(e)
    aberrant = e > max(SEUIL_SIGMA * sigma, SEUIL_MIN_PX)
    if aberrant.any():                       # champ réajusté sans eux, puis valeur du champ
        champ = ChampRayons2D(obj, uv, exclus=aberrant, centre=centre, rayon=rayon)
        out[ids[aberrant]] = champ(obj[aberrant])

    # 2. coins manquants : lus sur le champ s'ils sont entourés de coins détectés et dans l'image
    manquants = np.setdiff1d(np.arange(N), ids)
    ajoutes = 0
    if len(manquants):
        bons = obj[~aberrant]
        d = np.sqrt(((echiquier[manquants][:, None, :] - bons[None, :, :]) ** 2).sum(-1))
        entoures = (d <= RAYON_CARRES * carre).sum(1) >= VOISINS_MIN
        p = champ(echiquier[manquants])
        w, h = taille_image
        m = MARGE_IMAGE_PX
        dedans = (p[:, 0] >= m) & (p[:, 0] <= w - 1 - m) & (p[:, 1] >= m) & (p[:, 1] <= h - 1 - m)
        ok = entoures & dedans
        out[manquants[ok]] = p[ok]
        ajoutes = int(ok.sum())
    if verbose:
        print(f"Ray2D : {len(ids)} coins détectés, {int(aberrant.sum())} aberrant(s) remplacé(s), "
              f"{ajoutes} manquant(s) ajouté(s), écart robuste au champ {sigma:.3f} px")
    return out, int(aberrant.sum()), ajoutes


def coins_image(img, board, charuco_xy, charuco_ids, verbose=True):
    """Tous les coins d'une image au format de data_library.complete_missing_points :
    tableau (nombre de coins, 3) = colonne, ligne, numéro (NaN si le coin n'est pas prédit)."""
    echiquier = np.asarray(board.getChessboardCorners(), float)[:, :2]
    h, w = img.shape[:2]
    coins, _, _ = nettoyer_et_completer(echiquier, charuco_ids, charuco_xy, (w, h),
                                        float(board.getSquareLength()), verbose=verbose)
    return np.c_[coins, np.arange(len(echiquier), dtype=float)]
