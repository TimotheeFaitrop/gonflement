"""Calibration stéréo à partir des seules vues inclinées de la mire (sans plans z), pour les données GC.

    calibrer_opencv(vues, sortie, degre, mire)     -> <sortie>/opencv_stereo.npz (+ bilan_calibration.json)
    calibrer_pycaso(methode, pform, vues, sortie, mire, ...)
                                                   -> L_constants.npy / S_constants0.npy + S_constants.npy /
                                                      A_Zernike.npy (+ bilan_calibration.json)

Principe
--------
1. Coins ChArUco de chaque vue (paires gauche / droite de même nom dans video_extenso_left / _right).
2. OpenCV : chaque caméra est calibrée sur toutes ses vues (cv2.calibrateCamera), puis la position de
   la caméra droite par rapport à la gauche (cv2.stereoCalibrate, caméras fixées).
3. Repère de mesure : la mire de la vue la plus « de face » pour la caméra gauche (choisie
   automatiquement, ou vue_reference). X le long des colonnes de la mire, Y le long des lignes, Z
   compté vers les caméras (comme le signe_z des calibrations par plans). Unités : mm.
4. PyCaSo : sans plans z, la hauteur des coins n'est pas connue directement. Elle est donnée par la
   calibration OpenCV : pour chaque vue, la pose de la mire place chacun de ses coins en 3D dans le
   repère de mesure. Lagrange, Soloff et Zernike sont ajustés sur ces coins 3D (mêmes polynômes et
   mêmes fichiers que la calibration par plans z, relus tels quels par la reconstruction).

Le modèle OpenCV est écrit au même format que interface_gonflement/opencv_stereo.calibrer : la
reconstruction (ModeleOpenCV) le relit sans changement.
"""

import json
import sys
from pathlib import Path

import cv2
import numpy as np


def _opencv_stereo():
    try:
        from interface_gonflement import opencv_stereo
    except ImportError:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "interface_gonflement"))
        import opencv_stereo
    return opencv_stereo


# Mires : (carrés en x, carrés en y, côté du carré en mm, dictionnaire ArUco, marqueur / carré, legacy)
MIRES = {
    "CISIT": dict(ncx=12, ncy=12, sqr=7.5, dico="DICT_6X6_250", marqueur=0.5, legacy=None),
    "GC": dict(ncx=11, ncy=8, sqr=7.5, dico="DICT_4X4_50", marqueur=0.75, legacy=False),
}
MIN_COINS = 10                     # coins communs minimum pour garder une vue
MIN_VUES = 6                       # vues minimum pour calibrer


def detecteur(mire):
    """DetecteurCharuco pour une mire de MIRES (dict) ; legacy None = format ancien."""
    ocv = _opencv_stereo()
    m = dict(mire)
    legacy = m.pop("legacy", None)
    return ocv.DetecteurCharuco(True if legacy is None else legacy, **m)


def coins_vues(dossier_vues, mire, sous_dossiers=("video_extenso_left", "video_extenso_right"),
               nettoyer=True):
    """Coins de chaque paire de vues : liste de (nom, {id: (col, ligne)} gauche, {id: ...} droite),
    taille (largeur, hauteur) des images et détecteur."""
    ocv = _opencv_stereo()
    try:
        from interface_gonflement.stereo_complex import paires_inclinees
    except ImportError:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "interface_gonflement"))
        from stereo_complex import paires_inclinees
    det = detecteur(mire)
    paires = paires_inclinees(dossier_vues, *sous_dossiers)
    if not paires:
        raise FileNotFoundError(f"Aucune paire de vues (même nom à gauche et à droite) dans {dossier_vues}")
    img0 = cv2.imread(str(paires[0][0]), cv2.IMREAD_UNCHANGED)
    if img0 is None:
        raise FileNotFoundError(f"Image illisible : {paires[0][0]}")
    taille = img0.shape[:2][::-1]
    vues = []
    print(f"Détection des coins de la mire {mire['ncx']} × {mire['ncy']} ({mire['dico']}) sur "
          f"{len(paires)} paires de vues...", flush=True)
    for g, d in paires:
        cg, cd = det.coins(g), det.coins(d)
        if nettoyer and ocv.NETTOYER_COINS:
            cg, cd = ocv.nettoyer(cg, det, taille), ocv.nettoyer(cd, det, taille)
        vues.append((Path(g).name, cg, cd))
    return vues, taille, det


def _pose_vers_monde(R_ref, t_ref):
    """Fonction p_camera_gauche -> p_monde (repère de la mire de la vue de référence, Z vers les caméras)."""
    def conv(P):
        Q = (np.asarray(P, float) - t_ref.reshape(1, 3)) @ R_ref        # R_refᵀ (P − t)
        Q[:, 2] *= -1.0                                                  # Z de la mire : vers les caméras
        return Q
    return conv


def calibrer_opencv(dossier_vues, dossier_sortie, degre=5, mire=None, vue_reference=None,
                    sous_dossiers=("video_extenso_left", "video_extenso_right"), figures=True):
    """Calibration OpenCV sur les vues inclinées seules. Renvoie (bilan, donnees) ;
    donnees = coins 3D (repère de mesure) et pixels gauche / droite, pour l'ajustement de PyCaSo."""
    ocv = _opencv_stereo()
    mire = mire or MIRES["GC"]
    vues, taille, det = coins_vues(dossier_vues, mire, sous_dossiers)
    flags = ocv.drapeaux(degre)
    gardees = [(n, cg, cd) for n, cg, cd in vues if len(set(cg) & set(cd)) >= MIN_COINS]
    ecartees = [n for n, cg, cd in vues if len(set(cg) & set(cd)) < MIN_COINS]
    print(f"Vues utilisées : {len(gardees)} sur {len(vues)}"
          + (f" ; écartées (moins de {MIN_COINS} coins communs) : {ecartees}" if ecartees else ""), flush=True)
    if len(gardees) < MIN_VUES:
        raise RuntimeError(f"{len(gardees)} vue(s) exploitable(s) : il en faut au moins {MIN_VUES} "
                           "(mire bien visible des deux caméras, inclinée dans plusieurs directions)")
    dossier_sortie = Path(dossier_sortie)
    dossier_sortie.mkdir(parents=True, exist_ok=True)

    # 1) chaque caméra, avec toutes les vues où elle voit assez de coins
    cams = []
    for c, nom in ((1, "gauche"), (2, "droite")):
        obj, img = [], []
        for v in gardees:
            ck = v[c]
            if len(ck) >= MIN_COINS:
                ids = sorted(ck)
                obj.append(det.coord_mire(ids))
                img.append(np.array([ck[i] for i in ids]))
        rms, K, d, rv, tv = ocv._calibrer_camera(obj, img, taille, flags)
        print(f"Caméra {nom} : erreur de reprojection {rms:.3f} px, focale {K[0, 0]:.0f} px", flush=True)
        cams.append((rms, K, d))

    # 2) position de la caméra droite / gauche, sur les coins vus des deux côtés
    obj, ig, idr = [], [], []
    for _, cg, cd in gardees:
        ids = sorted(set(cg) & set(cd))
        obj.append(np.ascontiguousarray(det.coord_mire(ids), np.float32).reshape(-1, 1, 3))
        ig.append(np.ascontiguousarray([cg[i] for i in ids], np.float32).reshape(-1, 1, 2))
        idr.append(np.ascontiguousarray([cd[i] for i in ids], np.float32).reshape(-1, 1, 2))
    critere = (cv2.TERM_CRITERIA_COUNT + cv2.TERM_CRITERIA_EPS, 300, 1e-12)
    (_, K1, d1), (_, K2, d2) = cams
    rms_st, K1, d1, K2, d2, R, T, _, _ = cv2.stereoCalibrate(
        obj, ig, idr, K1, d1, K2, d2, taille, criteria=critere, flags=cv2.CALIB_FIX_INTRINSIC | flags)
    rms_st2, K1b, d1b, K2b, d2b, Rb, Tb, _, _ = cv2.stereoCalibrate(       # affinage global
        obj, ig, idr, K1, d1, K2, d2, taille, criteria=critere, flags=cv2.CALIB_USE_INTRINSIC_GUESS | flags)
    if rms_st2 <= rms_st:
        rms_st, K1, d1, K2, d2, R, T = rms_st2, K1b, d1b, K2b, d2b, Rb, Tb
    print(f"Stéréo : erreur de reprojection {rms_st:.3f} px ; base {np.linalg.norm(T):.1f} mm ; "
          f"angle entre les caméras {np.degrees(np.linalg.norm(cv2.Rodrigues(R)[0])):.1f}°", flush=True)

    # 3) pose de la mire dans chaque vue (caméra gauche, coins communs) ; vue de référence = la plus de face
    poses = []
    for k, (n, cg, cd) in enumerate(gardees):
        ok, rv, tv = cv2.solvePnP(obj[k], ig[k], K1, d1)
        Rk = cv2.Rodrigues(rv)[0]
        inclinaison = np.degrees(np.arccos(min(1.0, abs(Rk[2, 2]))))   # normale de la mire / axe optique
        poses.append((n, Rk, tv.reshape(3), inclinaison))
    if vue_reference is not None:
        iref = next((k for k, p in enumerate(poses) if p[0] == vue_reference), None)
        if iref is None:
            raise ValueError(f"Vue de référence {vue_reference} absente des vues utilisées")
    else:
        iref = int(np.argmin([p[3] for p in poses]))
    nom_ref, R_ref, t_ref, inc_ref = poses[iref]
    print(f"Repère de mesure : mire de la vue {nom_ref} (inclinée de {inc_ref:.1f}° / axe optique gauche), "
          "X le long des colonnes, Y le long des lignes, Z vers les caméras", flush=True)

    # caméras dans le repère de mesure (avant le changement de signe de Z, appliqué par signe_z = −1)
    R1, t1 = R_ref, t_ref
    R2, t2 = R @ R_ref, (R @ t_ref.reshape(3, 1) + T).reshape(3)
    camg, camd = ocv._Camera(K1, d1, R1, t1), ocv._Camera(K2, d2, R2, t2)
    signe_z = -1.0

    # 4) coins 3D (pose de la mire) et triangulés : écarts
    vers_monde = _pose_vers_monde(R_ref, t_ref)
    X3, L, Rp, vue_de = [], [], [], []
    for k, (n, Rk, tk, _) in enumerate(poses):
        cg, cd = gardees[k][1], gardees[k][2]
        ids = sorted(set(cg) & set(cd))
        Pcam = det.coord_mire(ids) @ Rk.T + tk
        X3.append(vers_monde(Pcam))
        L.append(np.array([cg[i] for i in ids]))
        Rp.append(np.array([cd[i] for i in ids]))
        vue_de += [k] * len(ids)
    X3, L, Rp, vue_de = np.vstack(X3), np.vstack(L), np.vstack(Rp), np.asarray(vue_de)
    Xt, skew = ocv._trianguler(camg, camd, signe_z, L, Rp)
    ecart = Xt - X3
    # échelle : distance entre coins voisins triangulés, comparée au côté du carré
    pas = []
    for k in np.unique(vue_de):
        P = Xt[vue_de == k]
        d_ = np.linalg.norm(P[:, None] - P[None], axis=-1)
        d_[d_ == 0] = np.inf
        pas += list(d_.min(axis=1))
    pas = np.asarray(pas)
    bilan = {
        "methode": "OpenCV (vues inclinées seules)", "coefficients_distorsion": int(degre),
        "mire": {k: v for k, v in mire.items()}, "vues": len(vues), "vues_utilisees": len(gardees),
        "vues_ecartees": ecartees, "vue_reference": nom_ref, "inclinaison_vue_reference_deg": float(inc_ref),
        "image_largeur_px": int(taille[0]), "image_hauteur_px": int(taille[1]),
        "reprojection_rms_px": [float(cams[0][0]), float(cams[1][0])], "reprojection_stereo_rms_px": float(rms_st),
        "base_mm": float(np.linalg.norm(T)), "signe_z": signe_z,
        "skew_rms_mm": float(np.sqrt(np.nanmean(skew ** 2))),
        "ecart_triangulation_rms_xyz_mm": float(np.sqrt((ecart ** 2).sum(1).mean())),
        "pas_coins_moyen_mm": float(np.mean(pas)), "pas_coins_ecart_type_mm": float(np.std(pas)),
        "cote_carre_mm": float(mire["sqr"]),
    }
    np.savez(dossier_sortie / ocv.FICHIER_MODELE,
             K1=camg.K, d1=camg.d, R1=camg.R, t1=camg.t, K2=camd.K, d2=camd.d, R2=camd.R, t2=camd.t,
             signe_z=signe_z, degre=int(degre), z_list=np.array([]), largeur=int(taille[0]),
             hauteur=int(taille[1]))
    (dossier_sortie / ocv.FICHIER_BILAN).write_text(json.dumps(bilan, indent=2, ensure_ascii=False),
                                                    encoding="utf-8")
    print(f"Coins triangulés / pose de la mire : écart RMS {bilan['ecart_triangulation_rms_xyz_mm']:.4f} mm ; "
          f"écart des rayons {bilan['skew_rms_mm']:.4f} mm ; pas des coins {np.mean(pas):.4f} ± "
          f"{np.std(pas):.4f} mm (carré : {mire['sqr']:g} mm)", flush=True)
    if figures:
        _figure_coins(dossier_sortie, Xt, vue_de, "OpenCV (vues inclinées)")
    donnees = {"x": X3.T, "Xc1": L.T, "Xc2": Rp.T, "vue": vue_de, "taille": taille}
    return bilan, donnees


def _figure_coins(dossier, P, vue, titre):
    import matplotlib
    import matplotlib.pyplot as plt
    if matplotlib.get_backend().lower() != "agg":
        pass
    ax = plt.figure().add_subplot(111, projection="3d")
    ax.scatter(P[:, 0], P[:, 1], P[:, 2], s=3, c=vue, cmap="tab20")
    ax.set_xlabel("X (mm)"), ax.set_ylabel("Y (mm)"), ax.set_zlabel("Z (mm)")
    ax.set_title(f"{titre} - coins de la mire (une couleur par vue)")
    plt.savefig(Path(dossier) / "Coord3D_vues.png")
    plt.close("all")


# ---------------------------------------------------------------- PyCaSo sur les coins 3D

def _pycaso():
    d = str(Path(__file__).resolve().parent)
    if d not in sys.path:
        sys.path.insert(0, d)
    try:
        from Pycaso import pycaso as pcs
    except ModuleNotFoundError:
        import pycaso as pcs
    return pcs


def calibrer_pycaso(methode, pform, dossier_vues, dossier_sortie, mire=None, degre_opencv=5,
                    rejet_aberrants=None, vue_reference=None,
                    sous_dossiers=("video_extenso_left", "video_extenso_right")):
    """Lagrange, Soloff ou Zernike ajusté sur les coins 3D donnés par la calibration OpenCV des vues.

    Écrit dans dossier_sortie les mêmes fichiers que la calibration par plans z (L_constants.npy,
    S_constants0.npy + S_constants.npy, A_Zernike.npy), 3D_coordinates/3D_coordinates_<méthode>.npy,
    le modèle OpenCV intermédiaire (sous-dossier opencv_vues/) et bilan_calibration.json.
    Renvoie les constantes (comme Calibration.lagrange / soloff / zernike).
    """
    pcs = _pycaso()
    solvel = pcs.solvel
    dossier_sortie = Path(dossier_sortie)
    dossier_sortie.mkdir(parents=True, exist_ok=True)
    print("Étape 1 : calibration OpenCV des vues inclinées (pour placer les coins en 3D)", flush=True)
    _, don = calibrer_opencv(dossier_vues, dossier_sortie / "opencv_vues", degre_opencv, mire,
                             vue_reference, sous_dossiers, figures=False)
    x, Xc1, Xc2 = don["x"], don["Xc1"], don["Xc2"]
    taille = don["taille"]
    dims = [int(taille[1]), int(taille[0]), int(taille[1]), int(taille[0])]   # [h1, l1, h2, l2]
    print(f"Étape 2 : {methode} sur {x.shape[1]} coins 3D", flush=True)
    pcs.REJET_ABERRANTS = rejet_aberrants
    u1, u2 = (Xc1[0], Xc1[1]), (Xc2[0], Xc2[1])
    if methode == "Lagrange":
        M = solvel.Lagrange_Polynome({"polynomial_form": int(pform)}).pol_form(u1, u2)
        A = np.asarray(pcs._ajuster_polynome(x, M, "Lagrange"))
        np.save(dossier_sortie / "L_constants.npy", A)
        constantes, retour = (A,), A
        identif = lambda a, b: pcs.Lagrange_identification(a, b, A, int(pform))
    elif methode == "Zernike":
        M = solvel.Zernike_Polynome({"polynomial_form": int(pform)}).pol_form(u1, u2, dims)
        A = np.asarray(pcs._ajuster_polynome(x, M, "Zernike"))
        np.save(dossier_sortie / "A_Zernike.npy", A)
        constantes, retour = (A,), A
        identif = lambda a, b: pcs.Zernike_identification(a, b, A, int(pform), dims)
    elif methode == "Soloff":
        S0, S = [], []
        for X in (Xc1, Xc2):
            for liste, forme in ((S0, 1), (S, int(pform))):
                M = solvel.Soloff_Polynome({"polynomial_form": forme}).pol_form(x)
                liste.append(np.matmul(X, np.linalg.pinv(M)))
        S0, S = np.asarray(S0), np.asarray(S)
        np.save(dossier_sortie / "S_constants0.npy", S0)
        np.save(dossier_sortie / "S_constants.npy", S)
        retour = (S0, S)
        identif = lambda a, b: pcs.Soloff_identification(a, b, S0, S, Soloff_pform=int(pform), method="curve_fit")
    else:
        raise ValueError(f"Méthode PyCaSo inconnue : {methode}")
    (dossier_sortie / "3D_coordinates").mkdir(exist_ok=True)
    np.save(dossier_sortie / "3D_coordinates" / f"3D_coordinates_{methode}.npy", x)

    # écart des coins identifiés par le modèle aux coins 3D de départ (sur un échantillon pour Soloff)
    idx = np.arange(x.shape[1])
    if methode == "Soloff" and len(idx) > 1500:
        idx = np.random.default_rng(0).choice(idx, 1500, replace=False)
    P = np.asarray(identif(Xc1[:, idx].T, Xc2[:, idx].T), float)
    ec = P - x[:, idx]
    rms = np.sqrt(np.nanmean(ec ** 2, axis=1))
    bilan = {"methode": f"{methode} (vues inclinées seules, coins 3D par OpenCV)", "forme": str(pform),
             "coins": int(x.shape[1]), "coins_controles": int(len(idx)),
             "rms_x_mm": float(rms[0]), "rms_y_mm": float(rms[1]), "rms_z_mm": float(rms[2]),
             "rms_xyz_mm": float(np.sqrt(np.nanmean((ec ** 2).sum(0)))),
             "mire": {k: v for k, v in (mire or MIRES["GC"]).items()}}
    (dossier_sortie / "bilan_calibration.json").write_text(json.dumps(bilan, indent=2, ensure_ascii=False),
                                                           encoding="utf-8")
    print(f"{methode} : écart des coins identifiés aux coins 3D (RMS) X {rms[0]:.4f}, Y {rms[1]:.4f}, "
          f"Z {rms[2]:.4f} mm", flush=True)
    return retour