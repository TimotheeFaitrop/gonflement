"""Comparaison de plusieurs calibrations (StereoComplex, OpenCV, Pycaso…) sur un même essai.

1. Calibration : chaque méthode est calibrée sur les MÊMES images de mire (ignoré si le dossier
   results_calib/<tag> existe déjà, sauf avec REFAIRE_CALIBRATIONS).
2. Précision : les coins de la mire de chaque plan z (détectés une seule fois, pour toutes les
   méthodes) sont reconstruits par chaque méthode et comparés à leurs coordonnées connues.
   Figures superposées : erreur moyenne en Z par plan, RMS 3D par plan, distribution des erreurs ;
   erreur de reprojection (px) et écart des rayons (mm) quand le modèle le permet.
3. Reconstruction de l'essai avec chaque calibration (ignorée si X3d/Y3d/Z3d existent déjà).
4. Anisotropie (mêmes réglages pour toutes) et figures superposées : b/a, angle, demi-axes a et b
   en fonction du niveau, une couleur par méthode.

Usage : régler les paramètres ci-dessous, puis  python3 comparer_calibrations.py
Figures : <results_calib>/comparaison/  et  <essai>/anisotropie/comparaison_methodes/
"""
from pathlib import Path

import cv2
import matplotlib.pyplot as plt
import numpy as np

from Pycaso.calibration_class import Calibration, _opencv_stereo
from Pycaso.reconstruction_class import Detect3D

# ============================================================== PARAMÈTRES

# images de la mire (contient video_extenso_left / video_extenso_right et hauteurs_calibration.txt)
DOSSIER_IMAGES_CALIB = "/home/jasonfeuillet/doctorat/code/Donnees_Gonflement/Donnees/2026_10_29/essai_def/Mesure_calib"
# essai à reconstruire (contient appariemment_et_suivi/Lp_final.npy) ; None = pas d'anisotropie
DOSSIER_ESSAI = None          # ex. "../Donnees_Gonflement/Donnees/2026_11_24/essai1"

# (méthode, degré, libellé des figures) ; degré : voir l'interface de calibration
METHODES = [
    ("StereoComplex", 10, "StereoComplex (nmax 10)"),
    ("OpenCV",        5,  "OpenCV (5 coef. distorsion)"),
    ("Zernike",       6,  "Pycaso Zernike (nZ 6)"),
]
ITERATIONS_PYCASO = 9               # itérations des méthodes Pycaso (Lagrange, Soloff, Zernike)
METHODE_COINS = "ray2d"             # coins de la mire pour Pycaso : "ray2d", "charuco" ou "hessienne"
REJET_ABERRANTS = 5.0               # Lagrange / Zernike : rejet à k écarts robustes (None = aucun)
Z_LIST = None                       # hauteurs des plans ; None = lues dans hauteurs_calibration.txt
VUES_INCLINEES = None               # dossier des vues inclinées (StereoComplex / OpenCV) ; None = aucune

REFAIRE_CALIBRATIONS = False        # True : recalibrer même si results_calib/<tag> existe
REFAIRE_RECONSTRUCTIONS = False     # True : reconstruire même si X3d/Y3d/Z3d existent
ETAT_PLAT = True                    # reconstruction de Lp_final_corrige.npy (comme 4_reconstruction)

# anisotropie : mêmes réglages pour toutes les méthodes (voir Pycaso/anisotropie_class.py)
IMAGES_ANISO = (-1,)                # images traitées (-1 = dernière)
REGLAGES_ANISO = dict(
    taille_grille=200, interpolation="rbf", masque="disque", rayon_masque=1.0,
    niveau_min=0.40, niveau_max=1.00, pas_niveau=0.01, tolerance=0.05,
    tolerance_reelle=0.20, points_reels=False, reference_deplacement=0, inverser_z=None,
)
AFFICHER = True                     # ouvrir les figures (elles sont enregistrées dans tous les cas)

# Avec les coins « hessienne » (méthode historique), Pycaso transpose la numérotation des coins :
# ses points sont en miroir de ceux de StereoComplex / OpenCV (X et Y échangés et comptés depuis
# l'autre bord). True = ces calibrations sont ramenées dans le repère commun pour la comparaison :
# X = ncy·carré − Y_pycaso, Y = ncx·carré − X_pycaso ; l'angle du grand axe devient 90° − angle.
# Le choix est fait pour chaque calibration d'après son coins.json (absent = ancienne calibration,
# donc « hessienne »). Avec "ray2d" ou "charuco", Pycaso est déjà dans le repère commun.
RAMENER_PYCASO = True
METHODES_PYCASO = ("Lagrange", "Soloff", "Zernike")

# ============================================================== CALIBRATIONS

TAGS = {m: Detect3D.METHODES[m][0] for m in Detect3D.METHODES}       # SC_{}, CV_{}, nZ_{}...


def liste_z():
    if Z_LIST is not None:
        return np.asarray(Z_LIST, float)
    lu = Calibration.lire_hauteurs(DOSSIER_IMAGES_CALIB)
    if lu is None:
        raise FileNotFoundError("hauteurs_calibration.txt introuvable : renseigner Z_LIST")
    if lu["z_table"]:
        return np.asarray(lu["z_table"], float)
    return Calibration.liste_z(lu["z_init"], lu["z_final"], lu["pas"])


def calibrer_toutes(z_list):
    """Lance les calibrations qui manquent. Renvoie le dossier results_calib."""
    calib = Calibration(DOSSIER_IMAGES_CALIB, z_list, show_plot=False, vues_inclinees=VUES_INCLINEES,
                        methode_coins=METHODE_COINS, rejet_aberrants=REJET_ABERRANTS)
    for methode, degre, lib in METHODES:
        dossier = calib.results_dir / TAGS[methode].format(degre)
        if dossier.is_dir() and Detect3D(dossier_essai=".", methode=methode, degre=degre)._complet(
                dossier, methode) and not REFAIRE_CALIBRATIONS:
            print(f"[{lib}] calibration déjà faite : {dossier}")
            continue
        print(f"[{lib}] calibration...")
        calib.run(methode, degre, ITERATIONS_PYCASO)
        plt.close("all")
    return calib.results_dir


MIROIR = {}                         # (méthode, degré) -> True si la calibration est en miroir


def en_miroir(methode, degre, results_dir=None):
    """True si les points de cette calibration Pycaso sont en miroir du repère commun."""
    cle = (methode, int(degre))
    if cle not in MIROIR:
        miroir = False
        if RAMENER_PYCASO and methode in METHODES_PYCASO:
            miroir = True                                   # ancienne calibration : hessienne
            if results_dir is not None:
                f = Path(results_dir) / TAGS[methode].format(degre) / Calibration.FICHIER_COINS
                if f.is_file():
                    import json
                    miroir = bool(json.loads(f.read_text(encoding="utf-8")).get("repere_miroir", True))
        MIROIR[cle] = miroir
    return MIROIR[cle]


def vers_repere_commun(methode, P, degre=None):
    """Points (n, 3) de la méthode -> repère de StereoComplex / OpenCV (voir RAMENER_PYCASO)."""
    if not (methode in METHODES_PYCASO and en_miroir(methode, degre if degre is not None else 0)):
        return P
    P = np.array(P, float)
    x, y = P[:, 0].copy(), P[:, 1].copy()
    P[:, 0] = Calibration.NCY * Calibration.SQR - y
    P[:, 1] = Calibration.NCX * Calibration.SQR - x
    return P


def angle_commun(methode, angle, degre=0):
    """Angle du grand axe (degrés, ]-90, 90]) dans le repère commun."""
    if not (methode in METHODES_PYCASO and en_miroir(methode, degre)):
        return angle
    a = (90.0 - np.asarray(angle, float) + 90.0) % 180.0 - 90.0
    return np.where(a == -90.0, 90.0, a)


def modele(methode, degre, results_dir, dossier_essai):
    """(Detect3D, constantes) : de quoi reconstruire des points avec cette calibration."""
    d = Detect3D(dossier_essai=dossier_essai, methode=methode, degre=degre, dossier_calib=results_dir,
                 etat_plat=ETAT_PLAT, enregistrer_figures=False, afficher_figures=False)
    return d, d.charger_constantes()


def comparer_precision(z_list, results_dir):
    """Coins de la mire reconstruits par chaque méthode, comparés aux coordonnées connues."""
    cvs = _opencv_stereo()
    images = [sorted(p for p in (Path(DOSSIER_IMAGES_CALIB) / s).glob("[0-9]*") if p.is_file())
              for s in ("video_extenso_left", "video_extenso_right")]
    images = [sorted(im, key=cvs._cle_nom) for im in images]
    det = cvs.DetecteurCharuco(cvs.format_mire(images[0] + images[1]))
    L, R, T, plan = [], [], [], []
    print("Détection des coins de la mire (commune à toutes les méthodes)...")
    for k, (g, d) in enumerate(zip(*images)):
        cg, cd = det.coins(g), det.coins(d)
        if cvs.NETTOYER_COINS:                     # coins aberrants remplacés (modèle de rayons 2D)
            taille = cv2.imread(str(g), cv2.IMREAD_UNCHANGED).shape[:2][::-1]
            cg, cd = cvs.nettoyer(cg, det, taille), cvs.nettoyer(cd, det, taille)
        communs = sorted(set(cg) & set(cd))
        if len(communs) < cvs.MIN_COINS:
            continue
        L.append(np.array([cg[i] for i in communs])); R.append(np.array([cd[i] for i in communs]))
        T.append(np.column_stack([cvs.coord_reference(communs), np.full(len(communs), z_list[k])]))
        plan += [k] * len(communs)
    L, R, T, plan = np.vstack(L), np.vstack(R), np.vstack(T), np.asarray(plan)

    ecarts = {}
    for methode, degre, lib in METHODES:
        d, cst = modele(methode, degre, results_dir, DOSSIER_IMAGES_CALIB)
        en_miroir(methode, degre, results_dir)
        P = vers_repere_commun(methode, np.column_stack(d.identifier(L, R, cst)), degre)
        if methode in METHODES_PYCASO:
            print(f"[{lib}] repère : {'en miroir (coins hessienne) -> ramené' if en_miroir(methode, degre) else 'commun'}")
        ecarts[lib] = T - P
        e = ecarts[lib]
        print(f"[{lib}] {len(e)} coins : RMS X {np.sqrt(np.nanmean(e[:, 0] ** 2)):.4f}  "
              f"Y {np.sqrt(np.nanmean(e[:, 1] ** 2)):.4f}  Z {np.sqrt(np.nanmean(e[:, 2] ** 2)):.4f}  "
              f"3D {np.sqrt(np.nanmean((e ** 2).sum(1))):.4f} mm")

    sortie = Path(results_dir) / "comparaison"
    sortie.mkdir(parents=True, exist_ok=True)
    comparer_cameras(L, R, T, plan, z_list, results_dir, sortie)
    k = np.unique(plan)
    fig, ax = plt.subplots(1, 3, figsize=(17, 5), layout="constrained")
    for n, (lib, e) in enumerate(ecarts.items()):
        c = f"C{n}"
        ax[0].plot(z_list[k], [np.nanmean(e[plan == i, 2]) for i in k], "o-", c=c, ms=4, label=lib)
        ax[1].plot(z_list[k], [np.sqrt(np.nanmean((e[plan == i] ** 2).sum(1))) for i in k], "o-", c=c,
                   ms=4, label=lib)
        n3d = np.sqrt((e ** 2).sum(1))
        ax[2].hist(n3d[np.isfinite(n3d)], bins=60, histtype="step", color=c, lw=1.5,
                   label=f"{lib} (RMS {np.sqrt(np.nanmean(n3d ** 2)):.3f} mm)")
    ax[0].axhline(0, c="k", lw=0.8, ls="--")
    ax[0].set(xlabel="Z du plan (mm)", ylabel="écart Z moyen (mm)", title="Erreur moyenne en Z par plan")
    ax[1].set(xlabel="Z du plan (mm)", ylabel="RMS 3D (mm)", title="Erreur 3D par plan")
    ax[2].set(xlabel="écart 3D (mm)", ylabel="coins", title="Distribution des erreurs")
    for a in ax:
        a.legend(fontsize=8)
    fig.suptitle(f"Précision des calibrations sur les coins de la mire - {DOSSIER_IMAGES_CALIB}")
    fig.savefig(sortie / "Comparaison_precision.svg")
    print(f"Figure enregistrée : {sortie / 'Comparaison_precision.svg'}")
    return ecarts


# ============================================================== REPROJECTION ET RAYONS

def _projeter_champ_rayons(champ, Xc, uv0, iterations=15, h=0.5):
    """Pixels (n, 2) dont le rayon d'un modèle central StereoComplex passe par les points Xc (n, 3),
    exprimés dans le repère de la caméra (Gauss-Newton à partir de uv0, en général le coin détecté)."""
    cible = Xc[:, :2] / Xc[:, 2:3]                         # coordonnées normalisées x/z, y/z
    uv = np.array(uv0, float)
    for _ in range(iterations):
        f0 = np.column_stack(champ._eval_xy(uv[:, 0], uv[:, 1]))
        fu = np.column_stack(champ._eval_xy(uv[:, 0] + h, uv[:, 1]))
        fv = np.column_stack(champ._eval_xy(uv[:, 0], uv[:, 1] + h))
        J = np.stack([(fu - f0) / h, (fv - f0) / h], axis=-1)            # (n, 2, 2)
        r = cible - f0
        ok = np.isfinite(J).all((1, 2)) & np.isfinite(r).all(1) & (np.abs(np.linalg.det(J)) > 0)
        du = np.zeros_like(uv)
        du[ok] = np.linalg.solve(J[ok], r[ok][..., None])[..., 0]
        uv += du
        if np.nanmax(np.abs(du)) < 1e-6:
            break
    return uv


def erreurs_cameras(methode, degre, cst, L, R, T):
    """(reprojection gauche (n,) px, reprojection droite (n,) px, écart des rayons (n,) mm).

    Reprojection : les coins de position connue T sont projetés dans chaque image avec le modèle,
    puis comparés aux coins détectés L, R. Rayons : distance entre le rayon gauche et le rayon droit
    des coins détectés. None quand le modèle ne le permet pas (Lagrange, Zernike : modèles directs
    pixels -> 3D, sans modèle de caméra ; Soloff : pas de rayons).
    """
    rep_g = rep_d = rayons = None
    if methode == "OpenCV":
        (m,) = cst
        Ti = T * np.array([1.0, 1.0, m.signe_z])
        rep_g = np.linalg.norm(m.camg.projeter(Ti) - L, axis=1)
        rep_d = np.linalg.norm(m.camd.projeter(Ti) - R, axis=1)
        rayons = m.ecarts(L, R)
    elif methode == "StereoComplex":
        (m,) = cst
        sm = m.modele
        XL = (T - m.t) @ np.linalg.inv(m.M).T                  # repère de la caméra gauche
        XR = XL @ np.asarray(sm.R_RL).T + np.asarray(sm.t_RL).reshape(3)
        rep_g = np.linalg.norm(_projeter_champ_rayons(sm.left, XL, L) - L, axis=1)
        rep_d = np.linalg.norm(_projeter_champ_rayons(sm.right, XR, R) - R, axis=1)
        rayons = m.ecarts(L, R)
    elif methode == "Soloff":
        try:
            try:
                import solve_library as solvel
            except ImportError:
                from Pycaso import solve_library as solvel
            S0, S = cst
            Tp = vers_repere_commun(methode, T, degre)     # symétrie : repère commun -> Pycaso
            M = solvel.Soloff_Polynome({"polynomial_form": int(degre)}).pol_form(Tp.T)
            X = np.matmul(S, M)                            # (caméra, axe, points)
            rep_g = np.linalg.norm(X[0].T - L, axis=1)
            rep_d = np.linalg.norm(X[1].T - R, axis=1)
        except Exception as e:                             # version de Pycaso différente
            print(f"  Soloff : reprojection impossible ({e})")
    return rep_g, rep_d, rayons


def comparer_cameras(L, R, T, plan, z_list, results_dir, sortie):
    """Erreurs de reprojection (px) et de rayon (mm) de chaque méthode, superposées."""
    rms = lambda v: float(np.sqrt(np.nanmean(np.asarray(v) ** 2)))
    res = {}
    print("\nErreurs de reprojection (px, coins de position connue projetés dans les images) "
          "et de rayon (mm, distance entre les rayons gauche et droit) :")
    for methode, degre, lib in METHODES:
        d, cst = modele(methode, degre, results_dir, DOSSIER_IMAGES_CALIB)
        rg, rd, ry = erreurs_cameras(methode, degre, cst, L, R, T)
        res[lib] = (rg, rd, ry)
        txt = (f"reprojection RMS gauche {rms(rg):.3f} px, droite {rms(rd):.3f} px" if rg is not None
               else "reprojection : sans objet (modèle direct pixels -> 3D)")
        txt += f" ; rayons RMS {rms(ry):.4f} mm" if ry is not None else " ; rayons : sans objet"
        print(f"[{lib}] {txt}")

    k = np.unique(plan)
    fig, ax = plt.subplots(2, 2, figsize=(15, 10), layout="constrained")
    for n, (lib, (rg, rd, ry)) in enumerate(res.items()):
        c = f"C{n}"
        if rg is not None:
            ax[0, 0].plot(z_list[k], [rms(rg[plan == i]) for i in k], "o-", c=c, ms=4, label=f"{lib}, gauche")
            ax[0, 0].plot(z_list[k], [rms(rd[plan == i]) for i in k], "s--", c=c, ms=4, label=f"{lib}, droite")
            tout = np.concatenate([rg, rd])
            ax[0, 1].hist(tout[np.isfinite(tout)], bins=60, histtype="step", color=c, lw=1.5,
                          label=f"{lib} (RMS {rms(tout):.3f} px)")
        if ry is not None:
            ax[1, 0].plot(z_list[k], [rms(ry[plan == i]) for i in k], "o-", c=c, ms=4, label=lib)
            ax[1, 1].hist(ry[np.isfinite(ry)], bins=60, histtype="step", color=c, lw=1.5,
                          label=f"{lib} (RMS {rms(ry):.4f} mm)")
    ax[0, 0].set(xlabel="Z du plan (mm)", ylabel="RMS (px)", title="Erreur de reprojection par plan")
    ax[0, 1].set(xlabel="erreur de reprojection (px)", ylabel="coins (gauche + droite)",
                 title="Distribution des erreurs de reprojection")
    ax[1, 0].set(xlabel="Z du plan (mm)", ylabel="RMS (mm)", title="Écart des rayons par plan")
    ax[1, 1].set(xlabel="écart des rayons (mm)", ylabel="coins", title="Distribution des écarts des rayons")
    sans = [lib for lib, (rg, _, ry) in res.items() if rg is None and ry is None]
    for a_ in ax.ravel():
        if a_.get_legend_handles_labels()[0]:
            a_.legend(fontsize=8)
    fig.suptitle("Erreurs de reprojection et de rayon" + (
        f"  (sans objet pour {', '.join(sans)} : modèle direct pixels → 3D)" if sans else ""))
    fig.savefig(sortie / "Comparaison_reprojection_rayons.svg")
    print(f"Figure enregistrée : {sortie / 'Comparaison_reprojection_rayons.svg'}\n")
    return res


# ============================================================== ANISOTROPIE

def anisotropie_toutes(results_dir):
    """Reconstruit l'essai avec chaque calibration, puis calcule l'anisotropie. {libellé: Anisotropie}."""
    from Pycaso.anisotropie_class import Anisotropie
    res = {}
    for methode, degre, lib in METHODES:
        d = Detect3D(dossier_essai=DOSSIER_ESSAI, methode=methode, degre=degre, dossier_calib=results_dir,
                     etat_plat=ETAT_PLAT, enregistrer_figures=False, afficher_figures=False)
        if d.infos_reconstruction() is None or REFAIRE_RECONSTRUCTIONS:
            print(f"[{lib}] reconstruction de l'essai...")
            d.lancer()
        else:
            print(f"[{lib}] reconstruction déjà faite : {d.dossier_sortie}")
        a = Anisotropie(dossier_essai=DOSSIER_ESSAI, source=d.dossier_sortie.name, images=IMAGES_ANISO,
                        tracer_ellipses=False, tracer_surface=False, enregistrer_resultats=True,
                        enregistrer_figures=False, afficher_figures=False, **REGLAGES_ANISO)
        print(f"[{lib}] anisotropie ({a.source})...")
        a.lancer()
        a.methode, a.degre = methode, degre
        en_miroir(methode, degre, results_dir)
        res[lib] = a
    return res


def tracer_anisotropie(res):
    """b/a, angle, a et b en fonction du niveau : une couleur par méthode, un symbole par image."""
    symboles = "osD^v<>p*h"
    fig, ax = plt.subplots(2, 2, figsize=(15, 10), layout="constrained")
    for n, (lib, a) in enumerate(res.items()):
        c = f"C{n}"
        for m, (num, r) in enumerate(a.resultats.items()):
            t = r["tableau"]
            if not len(t):
                print(f"[{lib}] image {num} : aucune ellipse ajustée")
                continue
            s = symboles[m % len(symboles)]
            nom = lib + (f", image {num}" if len(a.resultats) > 1 else "")
            if r["pente"] is not None:
                nom += f" : pente {r['pente']:.3f}"
                xx = np.array([a.niveau_min, a.niveau_max])
                ax[0, 0].plot(xx, r["pente"] * xx + r["ordonnee"], c=c, lw=1)
            ax[0, 0].scatter(t[:, 0], t[:, 4], c=c, marker=s, s=14, label=nom)
            ax[0, 1].scatter(t[:, 0], angle_commun(getattr(a, "methode", ""), t[:, 5], getattr(a, "degre", 0)),
                             c=c, marker=s,
                             s=14, label=lib)
            ax[1, 0].plot(t[:, 0], t[:, 2], s + "-", c=c, ms=3, lw=0.8, label=lib)
            ax[1, 1].plot(t[:, 0], t[:, 3], s + "-", c=c, ms=3, lw=0.8, label=lib)
    ax[0, 0].set(xlabel="niveau (fraction de Uz max)", ylabel="b / a", title="Anisotropie des ellipses de niveau")
    ax[0, 1].set(xlabel="niveau (fraction de Uz max)", ylabel="angle du grand axe (°)",
                 title="Orientation du grand axe / X", ylim=(-90, 90))
    ax[1, 0].set(xlabel="niveau (fraction de Uz max)", ylabel="a (mm)", title="Demi grand axe")
    ax[1, 1].set(xlabel="niveau (fraction de Uz max)", ylabel="b (mm)", title="Demi petit axe")
    for a_ in ax.ravel():
        if a_.get_legend_handles_labels()[0]:
            a_.legend(fontsize=8)
    fig.suptitle(f"Comparaison des calibrations - {DOSSIER_ESSAI}")
    sortie = Path(DOSSIER_ESSAI) / "anisotropie" / "comparaison_methodes"
    sortie.mkdir(parents=True, exist_ok=True)
    nom = "-".join(str(i) for i in IMAGES_ANISO)
    fig.savefig(sortie / f"Aniso_comparaison_{nom}.svg")
    print(f"Figure enregistrée : {sortie / f'Aniso_comparaison_{nom}.svg'}")
    # tableau récapitulatif
    print("\nMéthode | image | b/a moyen | pente")
    for lib, a in res.items():
        for num, r in a.resultats.items():
            t = r["tableau"]
            moy = np.mean(t[:, 4]) if len(t) else float("nan")
            pente = "—" if r["pente"] is None else f"{r['pente']:.4f}"
            print(f"{lib} | {num} | {moy:.4f} | {pente}")


if __name__ == "__main__":
    z = liste_z()
    print(f"{len(z)} plans : {z[0]:g} → {z[-1]:g} mm")
    dossier_calib = calibrer_toutes(z)
    comparer_precision(z, dossier_calib)
    if DOSSIER_ESSAI:
        tracer_anisotropie(anisotropie_toutes(dossier_calib))
    else:
        print("DOSSIER_ESSAI non renseigné : pas de comparaison d'anisotropie")
    if AFFICHER:
        plt.show()
