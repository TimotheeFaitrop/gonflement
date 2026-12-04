"""Interface tkinter de Correction : appariement de l'état plat avec la 1re image de l'essai.

À lancer après la détection des taches et avant la reconstruction.

Usage depuis un script placé à côté du dossier Pycaso/ :
    from Pycaso.correction_gui import run_correction_gui
    run_correction_gui()

Les valeurs proposées au départ sont les valeurs par défaut de Correction.__init__.
"""

import os
import re
import tkinter as tk
from pathlib import Path
from tkinter import ttk, messagebox, filedialog

from Pycaso.correction_class import Correction
from Pycaso.reconstruction_class import Detect3D
from Pycaso.style_gui import Style


# ----- outils tkinter (explorateur de dossiers ; style : Pycaso/style_gui.py) -----

_PAD = Style.PAD
_VERT, _ORANGE, _ROUGE, _GRIS = Style.VERT, Style.ORANGE, Style.ROUGE, Style.GRIS


# ----- dossiers -----

def _essai_recent(racine, secours, fichier="appariemment_et_suivi/Lp_final.npy"):
    """Dossier d'essai (racine/<date>/<essai>) contenant fichier, le plus récemment modifié."""
    try:
        trouves = [p for p in Path(racine).expanduser().glob(f"*/*/{fichier}") if p.is_file()]
    except OSError:
        trouves = []
    if not trouves:
        return secours
    plus_recent = max(trouves, key=lambda p: p.stat().st_mtime)
    return str(plus_recent.parents[len(Path(fichier).parts) - 1])


def _dossier_depart(prefere, secours="."):
    """prefere s'il existe ; sinon le premier dossier existant en remontant depuis secours."""
    d = os.path.abspath(os.path.expanduser(prefere))
    if os.path.isdir(d):
        return d
    d = os.path.abspath(secours or ".")
    while not os.path.isdir(d) and os.path.dirname(d) != d:
        d = os.path.dirname(d)
    return d


def _parcourir_essai(parent, var, prefere, titre="Dossier de l'essai (ex. Expériences/<date>/essai1)"):
    """Explorateur de dossiers commençant dans prefere ; écrit le choix dans var (StringVar)."""
    d = filedialog.askdirectory(initialdir=_dossier_depart(prefere, var.get().strip()),
                                parent=parent, title=titre)
    if d:
        try:
            rel = os.path.relpath(d)
        except ValueError:                 # Windows : autre lecteur que le dossier d'exécution
            rel = ".."
        var.set(d if rel.startswith("..") else rel)


class CorrectionGUI:
    """Fenêtre de saisie des paramètres de Correction."""

    CASES = [
        ("controle_stereo", "Contrôle : les deux taches plates doivent aussi être appariées gauche/droite"),
        ("enregistrer_figures", "Enregistrer la figure (appariemment_et_suivi/correction/)"),
        ("afficher_figures", "Afficher la figure à la fin"),
    ]
    MODELES = ("affine", "homographie", "polynome2", "polynome3")     # ceux d'AppariementStereo
    PAD = _PAD

    def __init__(self):
        self.result = None
        self.root = tk.Tk()
        self.root.title("Correction par l'état plat")
        Style.appliquer(self.root)
        self.corps = Style.zone_defilante(self.root)    # page défilante
        self._creer_variables(Correction())        # valeurs par défaut de la classe
        self._construire()
        for k in ("dossier_essai", "prefixe_photo"):
            self.v[k].trace_add("write", self._maj)
        self._maj()

    def ask(self):
        """Affiche la fenêtre ; renvoie un Correction rempli, ou None si annulé."""
        self.root.mainloop()
        return self.result

    # ----- construction -----

    def _creer_variables(self, c):
        self.v = {
            "dossier_essai": tk.StringVar(value=_essai_recent(Detect3D.DOSSIER_PARCOURIR, c.dossier_essai)),
            "prefixe_photo": tk.StringVar(value=c.prefixe_photo),
            "taille_min_pix": tk.StringVar(value=str(c.taille_min_pix)),
            "taille_max_pix": tk.StringVar(value=str(c.taille_max_pix)),
            "w_spots": tk.BooleanVar(value=bool(c.w_spots)),
            "seuil_appariement": tk.StringVar(value=f"{c.seuil_appariement:g}"),
            "degre_recalage": tk.StringVar(value=str(c.degre_recalage)),
            "recherche_angle": tk.StringVar(value=f"{c.recherche_angle:g}"),
            "recherche_decalage": tk.StringVar(value=f"{c.recherche_decalage:g}"),
            "seuils_recalage": tk.StringVar(value=" ".join(f"{s:g}" for s in c.seuils_recalage)),
            "modele_recalage": tk.StringVar(value=c.modele_recalage),
        }
        for nom, _ in self.CASES:
            self.v[nom] = tk.BooleanVar(value=bool(getattr(c, nom)))

    def _bloc(self, titre, ligne):
        f = ttk.LabelFrame(self.corps, text=titre)
        f.grid(row=ligne, column=0, sticky="ew", **self.PAD)
        f.columnconfigure(2, weight=1)
        return f

    def _aide(self, f, texte, ligne, colonne=2):
        lbl = ttk.Label(f, text=texte, foreground=_GRIS)
        lbl.grid(row=ligne, column=colonne, sticky="w", **self.PAD)
        return lbl

    def _entree(self, f, ligne, texte, cle, aide):
        ttk.Label(f, text=texte).grid(row=ligne, column=0, sticky="w", **self.PAD)
        e = ttk.Entry(f, textvariable=self.v[cle], width=16)
        e.grid(row=ligne, column=1, sticky="w", **self.PAD)
        return e, self._aide(f, aide, ligne)

    def _construire(self):
        pad = self.PAD

        # --- Essai ---
        f = self._bloc("Essai", 0)
        ttk.Label(f, text="Dossier de l'essai").grid(row=1, column=0, sticky="w", **pad)
        l = ttk.Frame(f)
        l.grid(row=1, column=1, columnspan=2, sticky="w", **pad)
        ttk.Entry(l, textvariable=self.v["dossier_essai"], width=60).grid(row=0, column=0)
        ttk.Button(l, text="…", width=3, command=self._parcourir).grid(row=0, column=1, padx=(4, 0))
        self.lbl_Lp = ttk.Label(f, wraplength=640, justify="left")
        self.lbl_Lp.grid(row=2, column=0, columnspan=3, sticky="w", **pad)

        # --- Photos de l'état plat ---
        f = self._bloc("Photos de l'état plat (avant serrage, dans video_extenso_left / _right)", 1)
        self._entree(f, 0, "Préfixe des photos", "prefixe_photo", "photos <préfixe>_L.* et <préfixe>_R.*")
        self.lbl_photos = ttk.Label(f, wraplength=640, justify="left")
        self.lbl_photos.grid(row=1, column=0, columnspan=3, sticky="w", **pad)
        self._entree(f, 2, "Aire min d'une tache (px)", "taille_min_pix", "comme la détection des taches de l'essai")
        self._entree(f, 3, "Aire max d'une tache (px)", "taille_max_pix", "")
        ttk.Checkbutton(f, text="Taches blanches sur fond sombre", variable=self.v["w_spots"]).grid(
            row=4, column=0, columnspan=3, sticky="w", **pad)

        # --- Appariement ---
        f = self._bloc("Appariement photo plate → 1re image de l'essai (sur chaque caméra)", 2)
        ttk.Label(f, text="Recherche initiale").grid(row=0, column=0, sticky="w", **pad)
        lr = ttk.Frame(f)
        lr.grid(row=0, column=1, columnspan=2, sticky="w", **pad)
        ttk.Label(lr, text="rotation ±").grid(row=0, column=0, padx=(0, 4))
        ttk.Entry(lr, textvariable=self.v["recherche_angle"], width=8).grid(row=0, column=1)
        ttk.Label(lr, text="°    décalage ±").grid(row=0, column=2, padx=(4, 4))
        ttk.Entry(lr, textvariable=self.v["recherche_decalage"], width=8).grid(row=0, column=3)
        ttk.Label(lr, text="px   (mouvement max des taches dans l'image au serrage)",
                  foreground=_GRIS).grid(row=0, column=4, padx=(4, 0))
        self._entree(f, 1, "Degré du recalage", "degre_recalage",
                     "champ de déplacement plat → 1re image (2 à 5)")
        self._entree(f, 2, "Écart max d'appariement (px)", "seuil_appariement",
                     "après recalage ; 0 = auto (0,4 × espacement des taches)")
        ttk.Checkbutton(f, text=self.CASES[0][1], variable=self.v["controle_stereo"],
                        command=self._maj_controle).grid(row=3, column=0, columnspan=3, sticky="w", **pad)
        self.e_seuils, _ = self._entree(f, 4, "Seuils gauche/droite (px)", "seuils_recalage",
                                        "comme la détection, du plus large au plus serré")
        ttk.Label(f, text="Modèle gauche/droite").grid(row=5, column=0, sticky="w", **pad)
        self.cb_modele = ttk.Combobox(f, textvariable=self.v["modele_recalage"], state="readonly",
                                      values=list(self.MODELES), width=14)
        self.cb_modele.grid(row=5, column=1, sticky="w", **pad)
        self._aide(f, "transformation droite → gauche (polynome2 conseillé)", 5)

        # --- Résultats ---
        f = self._bloc("Résultats", 3)
        self.lbl_sortie = ttk.Label(f, wraplength=640, justify="left")
        self.lbl_sortie.grid(row=0, column=0, columnspan=3, sticky="w", **pad)
        for i, (nom, lib) in enumerate(self.CASES[1:], start=1):
            ttk.Checkbutton(f, text=lib, variable=self.v[nom]).grid(row=i, column=0, columnspan=3,
                                                                     sticky="w", **pad)
        self._maj_controle()

        # --- Boutons ---
        fb = ttk.Frame(self.corps)
        fb.grid(row=4, column=0, sticky="e", **pad)
        ttk.Button(fb, text="Annuler", command=self.root.destroy).grid(row=0, column=0, **pad)
        ttk.Button(fb, text="Lancer", command=self._on_ok).grid(row=0, column=1, **pad)
        self.root.bind("<Return>", lambda _e: self._on_ok())
        self.root.bind("<Escape>", lambda _e: self.root.destroy())

    # ----- dossiers -----

    def _parcourir(self):
        _parcourir_essai(self.root, self.v["dossier_essai"], Detect3D.DOSSIER_PARCOURIR)

    def _courant(self):
        """Correction portant le dossier et le préfixe saisis (pour les chemins)."""
        return Correction(dossier_essai=self.v["dossier_essai"].get().strip() or None,
                          prefixe_photo=self.v["prefixe_photo"].get().strip() or "photo_init",
                          taille_min_pix=0, taille_max_pix=0, w_spots=False,    # inutiles ici :
                          seuils_recalage=(1,), modele_recalage="affine")       # évite d'importer la détection

    # ----- mises à jour en direct -----

    def _maj(self, *_):
        c = self._courant()
        infos = c.infos_Lp(c.fichier_Lp)
        if infos:
            self.lbl_Lp.configure(text=f"✔ Lp_final.npy : {infos[0]} images, {infos[1]} taches "
                                       f"(image 0 = 1re image de l'essai, flambée)", foreground=_VERT)
        else:
            self.lbl_Lp.configure(text=f"✘ Lp_final.npy introuvable dans {c.dossier} : "
                                       "lancer d'abord la détection des taches", foreground=_ROUGE)
        lignes, tout = [], True
        for cote, (lettre, _, _) in Correction.CAMERAS.items():
            photo, masque = c.photo_plat(cote), c.masque(cote)
            ok = photo is not None and masque.is_file()
            tout &= ok
            lignes.append(f"{'✔' if ok else '✘'} {cote} : "
                          + (photo.name if photo else f"{c.prefixe_photo}_{lettre}.* absente")
                          + ("" if masque.is_file() else f", {masque.name} absent"))
        self.lbl_photos.configure(text="    ".join(lignes), foreground=_VERT if tout else _ROUGE)
        self.lbl_sortie.configure(text=f"Écrit {c.fichier_Lp_corrige}\n(image 0 = état plat, 1 = 1re image "
                                       "de l'essai) ; puis lancer la reconstruction en cochant « état plat ».")

    def _maj_controle(self, *_):
        etat = ["!disabled"] if self.v["controle_stereo"].get() else ["disabled"]
        self.e_seuils.state(etat)
        self.cb_modele.state(etat + (["readonly"] if self.v["controle_stereo"].get() else []))

    # ----- validation -----

    def _nombre(self, cle, nom, erreurs, type_=float, mini=None, strict=False, defaut=0):
        try:
            x = type_(self.v[cle].get().strip().replace(",", "."))
            if mini is not None and (x <= mini if strict else x < mini):
                raise ValueError
            return x
        except ValueError:
            borne = "" if mini is None else f" {'>' if strict else '≥'} {mini:g}"
            erreurs.append(f"{nom} : {'entier' if type_ is int else 'nombre'}{borne} attendu")
            return defaut

    def _on_ok(self):
        erreurs = []
        prefixe = self.v["prefixe_photo"].get().strip()
        if not prefixe:
            erreurs.append("Préfixe des photos : obligatoire")
        aire_min = self._nombre("taille_min_pix", "Aire min", erreurs, int, 1, defaut=100)
        aire_max = self._nombre("taille_max_pix", "Aire max", erreurs, int, 1, defaut=1000)
        if aire_min >= aire_max:
            erreurs.append("L'aire min doit être inférieure à l'aire max")
        seuil_app = self._nombre("seuil_appariement", "Écart max d'appariement", erreurs, float, 0)
        degre = self._nombre("degre_recalage", "Degré du recalage", erreurs, int, 1, defaut=3)
        if degre > 6:
            erreurs.append("Degré du recalage : 6 au plus")
        angle = self._nombre("recherche_angle", "Rotation cherchée", erreurs, float, 0, defaut=15.0)
        decalage = self._nombre("recherche_decalage", "Décalage cherché", erreurs, float, 0,
                                strict=True, defaut=200.0)
        txt = self.v["seuils_recalage"].get().strip()
        try:
            seuils = tuple(float(s) for s in re.split(r"[;,\s]+", txt) if s)
            if not seuils or min(seuils) <= 0:
                raise ValueError
        except ValueError:
            seuils = (80.0, 30.0, 10.0)
            erreurs.append(f"Seuils gauche/droite : « {txt} » invalide (nombres positifs, ex. 80 30 10)")
        if not erreurs:
            c = self._courant()
            if not c.fichier_Lp.is_file():
                erreurs.append(f"Lp_final.npy introuvable dans {c.dossier} : lancer d'abord la détection")
            for cote, (lettre, _, _) in Correction.CAMERAS.items():
                if c.photo_plat(cote) is None:
                    erreurs.append(f"Photo {prefixe}_{lettre}.* introuvable dans {c.dossier_camera(cote)}")
                if not c.masque(cote).is_file():
                    erreurs.append(f"Masque introuvable : {c.masque(cote)}")
        if erreurs:
            messagebox.showerror("Paramètres invalides", "\n".join(erreurs), parent=self.root)
            return

        self.result = Correction(dossier_essai=self.v["dossier_essai"].get().strip(),
                                 prefixe_photo=prefixe,
                                 taille_min_pix=aire_min, taille_max_pix=aire_max,
                                 w_spots=self.v["w_spots"].get(),
                                 seuil_appariement=seuil_app, degre_recalage=degre,
                                 recherche_angle=angle, recherche_decalage=decalage,
                                 seuils_recalage=seuils, modele_recalage=self.v["modele_recalage"].get(),
                                 **{nom: self.v[nom].get() for nom, _ in self.CASES})
        self.root.destroy()


def run_correction_gui():
    """Demande les paramètres puis apparie l'état plat avec la 1re image (Lp_final_corrige.npy).

    Renvoie l'objet Correction (bilan dans .bilan), ou None si annulé.
    """
    correction = CorrectionGUI().ask()
    if correction is None:
        print("Annulé")
        return None
    print("Paramètres :", correction.parametres())
    correction.lancer()
    return correction