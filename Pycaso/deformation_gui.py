"""Interface tkinter de Deformation : saisie des paramètres puis calcul des champs de déformation.

Usage depuis un script placé à côté du dossier Pycaso/ :
    from Pycaso.deformation_gui import run_deformation_gui
    run_deformation_gui()

Les valeurs proposées au départ sont les valeurs par défaut de Deformation.__init__.
"""

import os
import tkinter as tk
from pathlib import Path
from tkinter import ttk, messagebox, filedialog

from matplotlib import colormaps

from Pycaso.correction_class import Correction
from Pycaso.deformation_class import Deformation
from Pycaso.pression_class import PressionUz
from Pycaso.pression_selection_point import choisir_point


def _choisir_point_titre(parent, pression, indice, titre):
    """choisir_point avec un titre de fenêtre ; sans titre si pression_selection_point.py est ancien."""
    try:
        return choisir_point(parent, pression, indice, titre=titre)
    except TypeError:
        return choisir_point(parent, pression, indice)
from Pycaso.reconstruction_class import Detect3D
from Pycaso.style_gui import Style


# ----- outils tkinter (choix des images, explorateur de dossiers ; style : Pycaso/style_gui.py) -----

_PAD = Style.PAD
_VERT, _ORANGE, _ROUGE, _GRIS = Style.VERT, Style.ORANGE, Style.ROUGE, Style.GRIS
_AIDE_IMAGES = "ex. 0, 10:20, -1   (a:b = de a à b inclus ; -1 = dernière)"
# colormaps proposées dans la liste ; n'importe quel autre nom matplotlib peut être tapé (ex. "Spectral", "viridis_r")
_COLORMAPS = ("viridis", "plasma", "inferno", "magma", "cividis", "turbo", "jet",
              "coolwarm", "RdBu_r", "seismic", "Spectral_r", "gray")


# ----- listes déroulantes ouvertes vers le haut (bas de page) -----

def _menu_vers_le_haut(cb):
    """La liste de la Combobox cb s'ouvre au-dessus du champ au lieu d'en dessous."""
    def placer():
        try:
            pop = cb.tk.call("ttk::combobox::PopdownWindow", cb)
            if not cb.tk.call("winfo", "ismapped", pop):
                cb.after(5, placer)                  # liste pas encore affichée
                return
            haut = int(cb.tk.call("winfo", "reqheight", pop))
            larg = int(cb.tk.call("winfo", "reqwidth", pop))
            cb.tk.call("wm", "geometry", pop, f"{max(larg, cb.winfo_width())}x{haut}"
                                              f"+{cb.winfo_rootx()}+{max(0, cb.winfo_rooty() - haut)}")
        except tk.TclError:
            pass

    precedent = cb.cget("postcommand")
    def avant():
        if precedent:
            cb.tk.call(precedent)
        cb.after(1, placer)
    cb.configure(postcommand=avant)


# ----- images -----

def _lire_images(texte):
    """'0, 10:13, -1' -> [0, 10, 11, 12, 13, -1] ; ValueError si mal écrit."""
    images = []
    for morceau in texte.replace(";", ",").split(","):
        morceau = morceau.strip()
        if not morceau:
            continue
        if ":" in morceau:
            a, b = (int(x) for x in morceau.split(":"))
            images.extend(range(a, b + 1) if a <= b else range(a, b - 1, -1))
        else:
            images.append(int(morceau))
    return images


def _ecrire_images(images):
    """[0, 10, 11, 12, 13, -1] -> '0, 10:13, -1' (suites de 3 et plus regroupées)."""
    morceaux, i, images = [], 0, list(images)
    while i < len(images):
        j = i
        while j + 1 < len(images) and images[j + 1] == images[j] + 1:
            j += 1
        if j - i >= 2:
            morceaux.append(f"{images[i]}:{images[j]}")
        else:
            morceaux.extend(str(n) for n in images[i:j + 1])
        i = j + 1
    return ", ".join(morceaux)


def _choisir_images(parent, nb, var, titre="Images"):
    """Fenêtre de cases à cocher (une par image 0..nb-1) ; écrit le choix dans var (StringVar)."""
    try:
        actuelles = {n % nb for n in _lire_images(var.get()) if -nb <= n < nb}
    except ValueError:
        actuelles = set()

    fen = Style.fenetre(parent, f"{titre} ({nb} images)")
    fen.transient(parent)
    fen.grab_set()
    cases = [tk.BooleanVar(value=i in actuelles) for i in range(nb)]
    COLONNES = 10

    # zone défilante (utile quand il y a beaucoup d'images)
    cadre = ttk.Frame(fen)
    cadre.grid(row=0, column=0, sticky="nsew", padx=6, pady=6)
    canvas = tk.Canvas(cadre, highlightthickness=0, background=Style.FOND,
                       height=min(400, 30 * ((nb + COLONNES - 1) // COLONNES) + 4))
    barre = ttk.Scrollbar(cadre, orient="vertical", command=canvas.yview)
    grille = ttk.Frame(canvas)
    canvas.create_window((0, 0), window=grille, anchor="nw")
    canvas.configure(yscrollcommand=barre.set)
    canvas.grid(row=0, column=0, sticky="nsew")
    barre.grid(row=0, column=1, sticky="ns")
    for i, v in enumerate(cases):
        ttk.Checkbutton(grille, text=f"{i:>3}", variable=v, width=5).grid(
            row=i // COLONNES, column=i % COLONNES, sticky="w", padx=2, pady=2)
    grille.update_idletasks()
    canvas.configure(width=grille.winfo_reqwidth(), scrollregion=canvas.bbox("all"))
    molette = lambda e: canvas.yview_scroll(-1 if (e.num == 4 or e.delta > 0) else 1, "units")
    for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
        fen.bind_all(seq, molette)

    def tout(val):
        for v in cases:
            v.set(val if val is not None else not v.get())

    def fermer():
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            fen.unbind_all(seq)
        fen.destroy()

    def valider():
        var.set(_ecrire_images([i for i, v in enumerate(cases) if v.get()]))
        fermer()

    fb = ttk.Frame(fen)
    fb.grid(row=1, column=0, sticky="ew", padx=6, pady=(0, 6))
    for j, (lib, val) in enumerate((("Tout", True), ("Aucune", False), ("Inverser", None))):
        ttk.Button(fb, text=lib, command=lambda v=val: tout(v)).grid(row=0, column=j, padx=2)
    ttk.Button(fb, text="Dernière", command=lambda: cases[-1].set(True)).grid(row=0, column=3, padx=2)
    fb.columnconfigure(4, weight=1)
    ttk.Button(fb, text="Annuler", command=fermer).grid(row=0, column=5, padx=2)
    ttk.Button(fb, text="OK", command=valider).grid(row=0, column=6, padx=2)
    fen.bind("<Return>", lambda _e: valider())
    fen.bind("<Escape>", lambda _e: fermer())
    fen.protocol("WM_DELETE_WINDOW", fermer)
    return fen


# ----- dossiers -----

def _essai_recent(racine, secours):
    """Dossier d'essai le plus récemment modifié contenant reconstruction/ (racine/<date>/<essai>)."""
    try:
        essais = [p.parent for p in Path(racine).expanduser().glob("*/*/reconstruction") if p.is_dir()]
    except OSError:
        essais = []
    if not essais:
        return secours
    return str(max(essais, key=lambda p: (p / "reconstruction").stat().st_mtime))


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


class DeformationGUI:
    """Fenêtre de saisie des paramètres de Deformation."""

    CASES = [
        ("exclusions_manuelles", "Retirer les taches exclues à la main (outil de retouche)"),
        ("nuage_3d", "Tracer aussi le nuage de points 3D"),
        ("nuage_deplacement", "Nuage 3D : tracer le déplacement z − z(image de référence) plutôt que z"),
        ("enregistrer_champs", "Enregistrer les champs calculés (champs_<n>.npz)"),
        ("enregistrer_figures", "Enregistrer les figures (.svg dans le dossier des résultats)"),
        ("afficher_figures", "Afficher les figures à la fin"),
    ]
    AIDE_INTERPOLATION = {
        "rbf": "comme getdef.py ; ne reproduit pas exactement un champ linéaire",
        "rbf_polynome": "RBF + polynôme de degré 1 : plus précis (thin_plate_spline conseillé)",
        "griddata": "linéaire par triangles : très rapide, gradients constants par triangle",
    }
    SENS = {"auto (dôme vers le haut)": None, "inverser": True, "garder": False}
    PAD = _PAD
    INCERTITUDES = {"écart-type selon θ (moyenne ± σ)": "ecart-type", "min - max selon θ": "min-max",
                    "aucune": "aucune"}
    ABSCISSES = {"r (mm)": "rayon", "angle φ (°)": "angle"}   # abscisse de chaque graphe de profils
    coord_axe = None                   # {"indice", "x", "y", "auto"} de la tache choisie à la main, sinon None

    def __init__(self):
        self.result = None
        self.root = tk.Tk()
        self.root.title("Champs de déformation")
        Style.appliquer(self.root)
        self.corps = Style.zone_defilante(self.root)    # page avec barre de défilement verticale
        self._creer_variables(Deformation())       # valeurs par défaut de la classe
        self._construire()
        self.v["dossier_essai"].trace_add("write", self._maj_sources)
        self.v["source"].trace_add("write", self._maj)
        for k in ("dossier_essai", "source"):          # autre essai / autre reconstruction : centre automatique
            self.v[k].trace_add("write", self._reinit_axe)
        self._maj_sources()
        self._maj_calcul()
        self._maj_carte()
        self._maj_epaisseur()
        self._maj_axe()

    def ask(self):
        """Affiche la fenêtre ; renvoie un Deformation rempli, ou None si annulé."""
        self.root.mainloop()
        return self.result

    # ----- construction -----

    def _creer_variables(self, d):
        self.v = {
            "dossier_essai": tk.StringVar(value=_essai_recent(Detect3D.DOSSIER_PARCOURIR, d.dossier_essai)),
            "source": tk.StringVar(value=d.source),
            "taille_grille": tk.StringVar(value=str(d.taille_grille)),
            "interpolation": tk.StringVar(value=d.interpolation),
            "fonction_rbf": tk.StringVar(value=d.fonction_rbf),
            "lissage": tk.StringVar(value=f"{d.lissage:g}"),
            "voisins": tk.StringVar(value=str(d.voisins)),
            "masque": tk.StringVar(value=d.masque),
            "rayon_masque": tk.StringVar(value=f"{d.rayon_masque:g}"),
            "reference_deplacement": tk.StringVar(value=str(d.reference_deplacement)),
            "images": tk.StringVar(value=_ecrire_images(d.images)),
            "sens_z": tk.StringVar(value=next(l for l, v in self.SENS.items() if v == d.inverser_z)),
            "colormap": tk.StringVar(value=d.colormap),
        }
        for nom, _ in self.CASES:
            self.v[nom] = tk.BooleanVar(value=bool(getattr(d, nom)))
        # cartographie K3 = f(K2)
        self.v["carte_k3_k2"] = tk.BooleanVar(value=d.carte_k3_k2)
        for cle, val in (("carte_debut", d.carte_images[0]), ("carte_fin", d.carte_images[1]),
                          ("taille_zone", d.taille_zone),
                         ("bins_k2", d.bins_k2), ("bins_k3", d.bins_k3)):
            self.v[cle] = tk.StringVar(value=str(val))
        self.v_grandeurs = {g: tk.BooleanVar(value=g in d.grandeurs) for g in Deformation.GRANDEURS}
        # profils radiaux
        self.v["profil_anneaux"] = tk.StringVar(value=str(d.profil_anneaux))
        self.v["profil_incertitude"] = tk.StringVar(
            value=next(k for k, v in self.INCERTITUDES.items() if v == d.profil_incertitude))
        self.v["point_axe"] = tk.StringVar(value="" if d.point_axe is None else str(d.point_axe))
        self.lignes_profil = []                 # une ligne = dict : cadre, graphe, grandeur, composante, images
        self.v["epaisseur_initiale"] = tk.StringVar(
            value="" if d.epaisseur_initiale is None else f"{d.epaisseur_initiale:g}")
        self.v_composantes = {c: tk.BooleanVar(value=c in d.composantes) for c in Deformation.COMPOSANTES}

    def _bloc(self, titre, ligne):
        f = ttk.LabelFrame(self.corps, text=titre)
        f.grid(row=ligne, column=0, sticky="ew", **self.PAD)
        f.columnconfigure(2, weight=1)
        return f

    def _aide(self, f, texte, ligne, colonne=2):
        lbl = ttk.Label(f, text=texte, foreground=_GRIS)
        lbl.grid(row=ligne, column=colonne, sticky="w", **self.PAD)
        return lbl

    def _construire(self):
        pad = self.PAD

        # --- Essai ---
        f = self._bloc("Essai", 0)
        ttk.Label(f, text="Dossier de l'essai").grid(row=1, column=0, sticky="w", **pad)
        ligne = ttk.Frame(f)
        ligne.grid(row=1, column=1, columnspan=2, sticky="w", **pad)
        ttk.Entry(ligne, textvariable=self.v["dossier_essai"], width=60).grid(row=0, column=0)
        ttk.Button(ligne, text="…", width=3, command=self._parcourir).grid(row=0, column=1, padx=(4, 0))
        ttk.Label(f, text="Reconstruction").grid(row=2, column=0, sticky="w", **pad)
        self.cb_source = ttk.Combobox(f, textvariable=self.v["source"], state="readonly", width=20)
        self.cb_source.grid(row=2, column=1, sticky="w", **pad)
        self.lbl_source = ttk.Label(f, wraplength=420, justify="left")
        self.lbl_source.grid(row=2, column=2, sticky="w", **pad)
        self.lbl_sortie = ttk.Label(f, foreground=_GRIS, wraplength=600)
        self.lbl_sortie.grid(row=3, column=0, columnspan=3, sticky="w", **pad)

        # --- Calcul ---
        f = self._bloc("Calcul", 1)
        ttk.Label(f, text="Taille de la grille").grid(row=0, column=0, sticky="w", **pad)
        ttk.Entry(f, textvariable=self.v["taille_grille"], width=16).grid(row=0, column=1, sticky="w", **pad)
        self._aide(f, "points par côté", 0)

        ttk.Label(f, text="Interpolation").grid(row=1, column=0, sticky="w", **pad)
        cb = ttk.Combobox(f, textvariable=self.v["interpolation"], state="readonly",
                          values=list(Deformation.INTERPOLATIONS), width=14)
        cb.grid(row=1, column=1, sticky="w", **pad)
        cb.bind("<<ComboboxSelected>>", self._changer_interpolation)
        self.lbl_interp = self._aide(f, "", 1)

        ttk.Label(f, text="Fonction radiale").grid(row=2, column=0, sticky="w", **pad)
        self.cb_fonction = ttk.Combobox(f, textvariable=self.v["fonction_rbf"], state="readonly", width=14)
        self.cb_fonction.grid(row=2, column=1, sticky="w", **pad)
        lr = ttk.Frame(f)
        lr.grid(row=2, column=2, sticky="w", **pad)
        ttk.Label(lr, text="lissage").grid(row=0, column=0, padx=(0, 4))
        self.e_lissage = ttk.Entry(lr, textvariable=self.v["lissage"], width=8)
        self.e_lissage.grid(row=0, column=1)
        ttk.Label(lr, text="voisins").grid(row=0, column=2, padx=(12, 4))
        self.e_voisins = ttk.Entry(lr, textvariable=self.v["voisins"], width=8)
        self.e_voisins.grid(row=0, column=3)
        ttk.Label(lr, text="(0 = sans lissage / toutes les taches)", foreground=_GRIS).grid(
            row=0, column=4, padx=(8, 0))

        ttk.Label(f, text="Masque").grid(row=3, column=0, sticky="w", **pad)
        cb = ttk.Combobox(f, textvariable=self.v["masque"], state="readonly",
                          values=list(Deformation.MASQUES), width=14)
        cb.grid(row=3, column=1, sticky="w", **pad)
        cb.bind("<<ComboboxSelected>>", self._maj_calcul)
        lm = ttk.Frame(f)
        lm.grid(row=3, column=2, sticky="w", **pad)
        ttk.Label(lm, text="rayon").grid(row=0, column=0, padx=(0, 4))
        self.e_rayon = ttk.Entry(lm, textvariable=self.v["rayon_masque"], width=8)
        self.e_rayon.grid(row=0, column=1)
        ttk.Label(lm, text="× demi-largeur de la zone initiale (disque) ; hors masque : NaN",
                  foreground=_GRIS).grid(row=0, column=2, padx=(8, 0))

        ttk.Label(f, text="Déplacements / image").grid(row=6, column=0, sticky="w", **pad)
        ttk.Entry(f, textvariable=self.v["reference_deplacement"], width=16).grid(row=6, column=1, sticky="w", **pad)
        self.lbl_reference = self._aide(f, "", 6)

        ttk.Label(f, text="Sens de z").grid(row=4, column=0, sticky="w", **pad)
        ttk.Combobox(f, textvariable=self.v["sens_z"], state="readonly", values=list(self.SENS),
                     width=22).grid(row=4, column=1, sticky="w", **pad)
        self._aide(f, "change seulement le signe de Uz et des composantes xz, yz de F et LE", 4)

        # --- Résultats ---
        f = self._bloc("Images et figures", 2)
        ttk.Label(f, text="Images à traiter").grid(row=0, column=0, sticky="w", **pad)
        li = ttk.Frame(f)
        li.grid(row=0, column=1, columnspan=2, sticky="w", **pad)
        ttk.Entry(li, textvariable=self.v["images"], width=30).grid(row=0, column=0)
        ttk.Button(li, text="Choisir…", command=self._choisir_images).grid(row=0, column=1, padx=(4, 8))
        ttk.Label(li, text=_AIDE_IMAGES, foreground=_GRIS).grid(row=0, column=2, sticky="w")

        ttk.Label(f, text="Grandeurs tracées").grid(row=1, column=0, sticky="nw", **pad)
        lg = ttk.Frame(f)
        lg.grid(row=1, column=1, columnspan=2, sticky="w", **pad)
        ligne_g, col_g = 0, 0
        for g, (titre, _) in Deformation.GRANDEURS.items():
            if g in ("I1", "h") and col_g:           # retour à la ligne avant les invariants et l'épaisseur
                ligne_g, col_g = ligne_g + 1, 0
            if g == "h":                             # épaisseur : case + saisie de h0 sur sa propre ligne
                le = ttk.Frame(lg)
                le.grid(row=ligne_g, column=0, columnspan=2, sticky="w", pady=1)
                ttk.Checkbutton(le, text=f"{g}  –  {titre}", variable=self.v_grandeurs[g],
                                command=self._maj_epaisseur).grid(row=0, column=0, sticky="w")
                ttk.Label(le, text="h0").grid(row=0, column=1, padx=(16, 4))
                self.e_epaisseur = ttk.Entry(le, textvariable=self.v["epaisseur_initiale"], width=8)
                self.e_epaisseur.grid(row=0, column=2)
                ttk.Label(le, text="mm, épaisseur à l'image 0 (état plat si source corrigée, "
                                   "sinon état serré)", foreground=_GRIS).grid(row=0, column=3, padx=(8, 0))
                ligne_g, col_g = ligne_g + 1, 0
                continue
            ttk.Checkbutton(lg, text=f"{g}  –  {titre}", variable=self.v_grandeurs[g]).grid(
                row=ligne_g, column=col_g, sticky="w", padx=(0, 16), pady=1)
            col_g += 1
            if col_g == 2:
                ligne_g, col_g = ligne_g + 1, 0

        ttk.Label(f, text="Composantes").grid(row=2, column=0, sticky="w", **pad)
        lc = ttk.Frame(f)
        lc.grid(row=2, column=1, columnspan=2, sticky="w", **pad)
        for k, c in enumerate(Deformation.COMPOSANTES):
            ttk.Checkbutton(lc, text=c, variable=self.v_composantes[c]).grid(
                row=k // 6, column=k % 6, sticky="w", padx=(0, 10))
        ttk.Label(lc, text="(des tenseurs ; yx, zx, zy : seulement pour F, non symétrique ; U trace x, y, z)",
                  foreground=_GRIS).grid(row=0, column=6, sticky="w")

        ttk.Label(f, text="Colormap").grid(row=3, column=0, sticky="w", **pad)
        lm = ttk.Frame(f)
        lm.grid(row=3, column=1, columnspan=2, sticky="w", **pad)
        ttk.Combobox(lm, textvariable=self.v["colormap"], values=list(_COLORMAPS), width=14).grid(row=0, column=0)
        ttk.Label(lm, text="(liste ou nom matplotlib à taper ; sur chaque page, une échelle commune "
                           "et une seule barre pour tous les graphiques)", foreground=_GRIS).grid(
            row=0, column=1, padx=(8, 0))

        for i, (nom, lib) in enumerate(self.CASES, start=4):
            ttk.Checkbutton(f, text=lib, variable=self.v[nom]).grid(row=i, column=0, columnspan=3,
                                                                     sticky="w", **pad)

        # --- Cartographie K3 = f(K2) ---
        f = self._bloc("Cartographie K3 = f(K2), colormap de la fréquence de chaque couple (K2,K3)", 3)
        ttk.Checkbutton(f, text="Tracer la fréquence (échelle log) des couples (K2, K3) "
                                "pour chaque zone de chaque frame de l'intervalle",
                        variable=self.v["carte_k3_k2"], command=self._maj_carte).grid(
            row=0, column=0, columnspan=3, sticky="w", **pad)
        self.e_carte = []                     # champs à griser quand la cartographie est décochée

        ttk.Label(f, text="Intervalle d'images").grid(row=1, column=0, sticky="w", **pad)
        li = ttk.Frame(f)
        li.grid(row=1, column=1, columnspan=2, sticky="w", **pad)
        for k, (lib, cle) in enumerate((("de", "carte_debut"), ("à", "carte_fin"))):
            ttk.Label(li, text=lib).grid(row=0, column=2 * k, padx=(0 if k == 0 else 12, 4))
            e = ttk.Entry(li, textvariable=self.v[cle], width=6)
            e.grid(row=0, column=2 * k + 1)
            self.e_carte.append(e)
        ttk.Label(li, text="(bornes incluses ; -1 = dernière ; l'image 0 n'a pas de déformation)",
                  foreground=_GRIS).grid(row=0, column=6, padx=(10, 0))

        ttk.Label(f, text="Cases du graphique").grid(row=3, column=0, sticky="w", **pad)
        lb = ttk.Frame(f)
        lb.grid(row=3, column=1, columnspan=2, sticky="w", **pad)
        for k, (lib, cle) in enumerate((("K2", "bins_k2"), ("K3", "bins_k3"))):
            ttk.Label(lb, text=lib).grid(row=0, column=2 * k, padx=(0 if k == 0 else 12, 4))
            e = ttk.Entry(lb, textvariable=self.v[cle], width=6)
            e.grid(row=0, column=2 * k + 1)
            self.e_carte.append(e)
        ttk.Label(lb, text="(finesse des axes K2 / K3 du graphique : 20 = grossier, 150 = fin)",
                  foreground=_GRIS).grid(row=0, column=4, padx=(10, 0))

        # --- Profils radiaux ---
        f = self._bloc("Profils radiaux : moyenne selon θ en fonction du rayon r (configuration initiale) - "
                       "un graphe = une fenêtre", 4)
        ttk.Label(f, text="Courbes").grid(row=0, column=0, sticky="nw", **pad)
        self.cadre_profils = ttk.Frame(f)
        self.cadre_profils.grid(row=0, column=1, columnspan=2, sticky="w", **pad)
        self.lbl_profils = ttk.Label(self.cadre_profils, foreground=_GRIS,
                                     text="aucune courbe : « + Ajouter une courbe » pour en tracer")
        lb = ttk.Frame(f)
        lb.grid(row=1, column=1, columnspan=2, sticky="w", **pad)
        ttk.Button(lb, text="+ Ajouter une courbe", command=self._ajouter_profil).grid(row=0, column=0)
        ttk.Button(lb, text="+ Nouveau graphe", command=lambda: self._ajouter_profil(nouveau_graphe=True)).grid(
            row=0, column=1, padx=(6, 0))
        ttk.Label(lb, text="une courbe par image de chaque ligne ; même numéro de graphe = même graphique "
                           "(grandeurs différentes possibles)", foreground=_GRIS).grid(row=0, column=2, padx=(10, 0))
        self.ligne_h0 = ttk.Frame(f)                  # visible seulement si une courbe trace l'épaisseur h
        ttk.Label(self.ligne_h0, text="Épaisseur initiale h0").grid(row=0, column=0, padx=(0, 4))
        ttk.Entry(self.ligne_h0, textvariable=self.v["epaisseur_initiale"], width=8).grid(row=0, column=1)
        ttk.Label(self.ligne_h0, text="mm, nécessaire pour h = h0 / J (épaisseur à l'image 0 : état plat si "
                                      "source corrigée, sinon état serré)", foreground=_ORANGE).grid(
            row=0, column=2, padx=(8, 0))
        la = ttk.Frame(f)
        la.grid(row=3, column=0, columnspan=3, sticky="w", **pad)
        ttk.Label(la, text="Anneaux").grid(row=0, column=0, padx=(0, 4))
        ttk.Entry(la, textvariable=self.v["profil_anneaux"], width=6).grid(row=0, column=1)
        ttk.Label(la, text="entre le centre et le bord").grid(row=0, column=2, padx=(4, 16))
        ttk.Label(la, text="Incertitude").grid(row=0, column=3, padx=(0, 4))
        cb = ttk.Combobox(la, textvariable=self.v["profil_incertitude"], state="readonly",
                          values=list(self.INCERTITUDES), width=30)
        cb.grid(row=0, column=4)
        _menu_vers_le_haut(cb)
        ttk.Label(la, text="Abscisse (par graphe) : r = distance au centre dans la configuration initiale ; "
                           "φ = angle depuis la verticale, vu du centre du plan initial (dôme reconstruit à "
                           "chaque image)", foreground=_GRIS, wraplength=760, justify="left").grid(
            row=1, column=0, columnspan=5, sticky="w", pady=(4, 0))
        ttk.Label(f, text="Centre").grid(row=4, column=0, sticky="w", **pad)
        lc = ttk.Frame(f)
        lc.grid(row=4, column=1, columnspan=2, sticky="w", **pad)
        ttk.Button(lc, text="Choisir sur la photo…", command=self._choisir_axe).grid(row=0, column=0)
        self.lbl_axe = ttk.Label(lc, foreground=_GRIS)
        self.lbl_axe.grid(row=0, column=1, padx=(10, 0))
        self._placer_profils()

        # --- Boutons ---
        fb = ttk.Frame(self.corps)
        fb.grid(row=5, column=0, sticky="e", **pad)
        ttk.Button(fb, text="Annuler", command=self.root.destroy).grid(row=0, column=0, **pad)
        ttk.Button(fb, text="Lancer", command=self._on_ok).grid(row=0, column=1, **pad)
        self.root.bind("<Return>", lambda _e: self._on_ok())
        self.root.bind("<Escape>", lambda _e: self.root.destroy())

    # ----- dossier de l'essai -----

    def _parcourir(self):
        _parcourir_essai(self.root, self.v["dossier_essai"], Detect3D.DOSSIER_PARCOURIR)

    def _courant(self):
        """Deformation portant le dossier et la source saisis (pour les chemins)."""
        return Deformation(dossier_essai=self.v["dossier_essai"].get().strip() or None,
                           source=self.v["source"].get() or None)

    # ----- mises à jour en direct -----

    def _maj_sources(self, *_):
        """Quand l'essai change : liste des reconstructions disponibles."""
        d = self._courant()
        sources = d.sources_disponibles()
        self.cb_source.configure(values=sources)
        if sources and self.v["source"].get() not in sources:
            self.v["source"].set(sources[0])        # déclenche _maj
        else:
            self._maj()

    def _maj(self, *_):
        d = self._courant()
        infos = d.infos()
        if infos:
            self.lbl_source.configure(text=f"✔ {infos[0]} images, {infos[1]} taches", foreground=_VERT)
        elif d.sources_disponibles():
            self.lbl_source.configure(text=f"✘ X3d/Y3d/Z3d incomplets dans {d.dossier_entree}",
                                      foreground=_ROUGE)
        else:
            self.lbl_source.configure(text=f"✘ aucune reconstruction dans {d.dossier_reconstruction} : "
                                           "lancer d'abord la reconstruction 3D", foreground=_ROUGE)
        if Correction.est_corrigee(d.dossier_entree):
            self.lbl_reference.configure(text="source corrigée : 0 = état plat, 1 = état serré (début de l'essai)",
                                         foreground=_VERT)
        else:
            self.lbl_reference.configure(text="image d'où sont comptés les déplacements (0 = première image)",
                                         foreground=_GRIS)
        self.lbl_sortie.configure(text=f"Résultats dans : {d.dossier_sortie}")

    def _changer_interpolation(self, *_):
        """Nouvelle interpolation : fonction radiale par défaut de cette interpolation."""
        fonctions = Deformation.INTERPOLATIONS[self.v["interpolation"].get()]
        self.v["fonction_rbf"].set(fonctions[0] if fonctions else "")
        self._maj_calcul()

    def _maj_calcul(self, *_):
        """Active seulement les champs utiles pour l'interpolation et le masque choisis."""
        interp = self.v["interpolation"].get()
        fonctions = Deformation.INTERPOLATIONS[interp]
        self.cb_fonction.configure(values=list(fonctions), state="readonly" if fonctions else "disabled")
        self.e_lissage.configure(state="normal" if fonctions else "disabled")
        self.e_voisins.configure(state="normal" if interp == "rbf_polynome" else "disabled")
        self.e_rayon.configure(state="normal" if self.v["masque"].get() == "disque" else "disabled")
        self.lbl_interp.configure(text=self.AIDE_INTERPOLATION.get(interp, ""))

    def _maj_carte(self, *_):
        """Les champs de la cartographie K3 = f(K2) ne sont actifs que si elle est cochée."""
        etat = "normal" if self.v["carte_k3_k2"].get() else "disabled"
        for e in self.e_carte:
            e.configure(state=etat)

    def _maj_epaisseur(self, *_):
        """La saisie de h0 n'est active que si l'épaisseur est cochée."""
        profil_h = self._profil_h()
        self.e_epaisseur.configure(state="normal" if self.v_grandeurs["h"].get() or profil_h else "disabled")
        if hasattr(self, "ligne_h0"):
            if profil_h:
                self.ligne_h0.grid(row=2, column=1, columnspan=2, sticky="w", **self.PAD)
            else:
                self.ligne_h0.grid_remove()

    def _profil_h(self):
        """Une courbe de profil trace-t-elle l'épaisseur h ?"""
        return any(l["grandeur"].get() == "h" for l in getattr(self, "lignes_profil", []))

    # ----- profils radiaux -----

    def _ajouter_profil(self, grandeur="U", composante="z", images="-1", graphe=None, nouveau_graphe=False,
                        abscisse=None):
        """Nouvelle ligne de courbe ; par défaut dans le même graphe que la ligne précédente."""
        numeros = [self._numero_graphe(l) for l in self.lignes_profil]
        numeros = [n for n in numeros if n is not None]
        if graphe is None:
            graphe = (max(numeros, default=0) + 1) if nouveau_graphe or not numeros else numeros[-1]
        if abscisse is None:                       # même abscisse que les autres courbes du graphe
            abscisse = next((l["abscisse"].get() for l in self.lignes_profil if self._numero_graphe(l) == graphe),
                            next(iter(self.ABSCISSES)))
        ligne = ttk.Frame(self.cadre_profils)
        item = {"cadre": ligne, "graphe": tk.StringVar(value=str(graphe)), "grandeur": tk.StringVar(value=grandeur),
                "composante": tk.StringVar(value=composante), "images": tk.StringVar(value=images),
                "abscisse": tk.StringVar(value=abscisse)}
        ttk.Label(ligne, text="graphe").grid(row=0, column=0, padx=(0, 4))
        ttk.Spinbox(ligne, textvariable=item["graphe"], from_=1, to=99, width=3).grid(row=0, column=1)
        cbg = ttk.Combobox(ligne, textvariable=item["grandeur"], state="readonly",
                           values=list(Deformation.GRANDEURS), width=5)
        cbg.grid(row=0, column=2, padx=(10, 0))
        _menu_vers_le_haut(cbg)
        item["cb_composante"] = ttk.Combobox(ligne, textvariable=item["composante"], state="readonly", width=8)
        item["cb_composante"].grid(row=0, column=3, padx=(4, 0))
        _menu_vers_le_haut(item["cb_composante"])
        ttk.Label(ligne, text="images").grid(row=0, column=4, padx=(10, 4))
        ttk.Entry(ligne, textvariable=item["images"], width=16).grid(row=0, column=5)
        ttk.Button(ligne, text="Choisir…", command=lambda: self._choisir_images_profil(item["images"])).grid(
            row=0, column=6, padx=(4, 0))
        ttk.Label(ligne, text="abscisse").grid(row=0, column=7, padx=(10, 4))
        cba = ttk.Combobox(ligne, textvariable=item["abscisse"], state="readonly", values=list(self.ABSCISSES),
                           width=10)
        cba.grid(row=0, column=8)
        _menu_vers_le_haut(cba)
        cba.bind("<<ComboboxSelected>>", lambda _e: self._synchroniser_abscisse(item))
        item["graphe"].trace_add("write", lambda *_: self._adopter_abscisse(item))
        ttk.Button(ligne, text="✕", width=3, command=lambda: self._retirer_profil(item)).grid(
            row=0, column=9, padx=(4, 0))
        cbg.bind("<<ComboboxSelected>>", lambda _e: self._maj_composantes(item))
        self.lignes_profil.append(item)
        self._maj_composantes(item)
        self._placer_profils()

    def _synchroniser_abscisse(self, item):
        """L'abscisse est commune à un graphe : la reporter sur les autres courbes du même graphe."""
        n = self._numero_graphe(item)
        for l in self.lignes_profil:
            if l is not item and n is not None and self._numero_graphe(l) == n:
                l["abscisse"].set(item["abscisse"].get())

    def _adopter_abscisse(self, item):
        """Courbe déplacée dans un graphe existant : elle prend l'abscisse de ce graphe."""
        n = self._numero_graphe(item)
        autre = next((l for l in self.lignes_profil if l is not item and n is not None
                      and self._numero_graphe(l) == n), None)
        if autre is not None:
            item["abscisse"].set(autre["abscisse"].get())

    @staticmethod
    def _numero_graphe(item):
        try:
            return int(item["graphe"].get())
        except ValueError:
            return None

    def _maj_composantes(self, item):
        """Composantes proposées selon la grandeur ; aucune pour un scalaire."""
        comps = Deformation.composantes_profil(item["grandeur"].get())
        if comps == ("",):
            item["composante"].set("")
            item["cb_composante"].configure(values=[], state="disabled")
        else:
            item["cb_composante"].configure(values=list(comps), state="readonly")
            if item["composante"].get() not in comps:
                item["composante"].set(comps[0])
        self._maj_epaisseur()

    def _retirer_profil(self, item):
        item["cadre"].destroy()
        self.lignes_profil.remove(item)
        self._placer_profils()
        self._maj_epaisseur()

    def _placer_profils(self):
        for k, item in enumerate(self.lignes_profil):
            item["cadre"].grid(row=k, column=0, sticky="w", pady=1)
        if self.lignes_profil:
            self.lbl_profils.grid_forget()
        else:
            self.lbl_profils.grid(row=0, column=0, sticky="w")

    def _choisir_images_profil(self, var):
        infos = self._courant().infos()
        if infos is None:
            messagebox.showerror("Images de la courbe", "X3d.txt introuvable : impossible de lister "
                                 "les images.\nVérifier le dossier de l'essai.", parent=self.root)
            return
        _choisir_images(self.root, infos[0], var, "Images de la courbe")

    def _maj_axe(self, *_):
        txt = self.v["point_axe"].get().strip()
        if not txt:
            texte = "automatique : tache la plus proche du centre de la zone initiale"
        else:
            c = self.coord_axe
            texte = f"tache {txt}" + (f" (x0 = {c['x']:.4g} mm, y0 = {c['y']:.4g} mm)" if c else "")
        self.lbl_axe.configure(text=texte)

    def _reinit_axe(self, *_):
        self.coord_axe = None
        self.v["point_axe"].set("")
        self._maj_axe()

    def _choisir_axe(self):
        d = self._courant()
        if d.infos() is None:
            messagebox.showerror("Centre des profils", "Aucune reconstruction choisie", parent=self.root)
            return
        p = PressionUz(dossier_essai=d.dossier_essai, source=d.source,
                       exclusions_manuelles=self.v["exclusions_manuelles"].get(),
                       inverser_z=self.SENS[self.v["sens_z"].get()])
        txt = self.v["point_axe"].get().strip()
        res = _choisir_point_titre(self.root, p, int(txt) if txt else None, "Centre des profils radiaux")
        if res is None:
            return
        self.coord_axe = None if res["auto"] else res
        self.v["point_axe"].set("" if res["auto"] else str(res["indice"]))
        self._maj_axe()

    def _choisir_images(self):
        infos = self._courant().infos()
        if infos is None:
            messagebox.showerror("Images à traiter", "X3d.txt introuvable : impossible de lister "
                                 "les images.\nVérifier le dossier de l'essai.", parent=self.root)
            return
        _choisir_images(self.root, infos[0], self.v["images"], "Images à traiter")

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
        taille = self._nombre("taille_grille", "Taille de la grille", erreurs, int, 10, defaut=100)
        lissage = self._nombre("lissage", "Lissage", erreurs, float, 0)
        voisins = self._nombre("voisins", "Voisins", erreurs, int, 0)
        rayon = self._nombre("rayon_masque", "Rayon du masque", erreurs, float, 0, strict=True, defaut=1.0)
        ref = self._nombre("reference_deplacement", "Image de référence des déplacements", erreurs, int)
        if self.v["interpolation"].get() == "rbf_polynome" and 0 < voisins < 10:
            erreurs.append("Voisins : 0 (toutes les taches) ou au moins 10")
        colormap = self.v["colormap"].get().strip() or "viridis"
        if colormap not in colormaps:
            erreurs.append(f"Colormap : « {colormap} » inconnue (noms matplotlib : viridis, plasma, coolwarm, "
                           "RdBu_r, gray... ; ajouter _r pour inverser)")

        # cartographie K3 = f(K2) : lue seulement si cochée (sinon valeurs par défaut de Deformation)
        carte = {"carte_k3_k2": False}
        bornes_carte = ()
        if self.v["carte_k3_k2"].get():
            debut = self._nombre("carte_debut", "Cartographie : première image", erreurs, int)
            fin = self._nombre("carte_fin", "Cartographie : dernière image", erreurs, int)
            pas = 1
            zone = 1
            bins_k2 = self._nombre("bins_k2", "Cartographie : cases en K2", erreurs, int, 2, defaut=150)
            bins_k3 = self._nombre("bins_k3", "Cartographie : cases en K3", erreurs, int, 2, defaut=150)

            if zone > taille:
                erreurs.append(f"Cartographie : mini-zone ({zone}) plus grande que la grille ({taille} points)")
            carte = dict(carte_k3_k2=True, carte_images=(debut, fin, pas), taille_zone=zone,
                         bins_k2=bins_k2, bins_k3=bins_k3)
            bornes_carte = (debut, fin)
        try:
            images = tuple(_lire_images(self.v["images"].get()))
            if not images:
                erreurs.append("Images à traiter : au moins une image")
        except ValueError:
            images = ()
            erreurs.append("Images : entiers ou plages a:b séparés par des virgules (ex. 0, 10:20, -1)")
        grandeurs = tuple(g for g, v in self.v_grandeurs.items() if v.get())
        # profils radiaux : une courbe par image de chaque ligne
        profils, images_profils, abscisses = [], (), {}
        for k, item in enumerate(self.lignes_profil, start=1):
            graphe = self._numero_graphe(item)
            if graphe is None or graphe < 1:
                erreurs.append(f"Profil {k} : numéro de graphe entier ≥ 1 attendu")
                continue
            try:
                ims = _lire_images(item["images"].get())
                if not ims:
                    raise ValueError
            except ValueError:
                erreurs.append(f"Profil {k} : images = entiers ou plages a:b (ex. -1 ou 5, 10:20)")
                continue
            abscisse = self.ABSCISSES[item["abscisse"].get()]
            abscisses.setdefault(graphe, []).append((k, item["abscisse"].get()))
            profils += [(item["grandeur"].get(), item["composante"].get(), n, graphe, abscisse) for n in ims]
            images_profils += tuple(ims)
        for graphe, lignes in sorted(abscisses.items()):   # une seule abscisse par graphe, vérifiée avant de lancer
            if len({a for _, a in lignes}) > 1:
                erreurs.append(f"Graphe {graphe} : abscisses différentes ("
                               + ", ".join(f"courbe {k} : {a}" for k, a in lignes)
                               + ") ; choisir la même pour toutes les courbes du graphe")
        anneaux = self._nombre("profil_anneaux", "Profils : anneaux", erreurs, int, 2, defaut=30)
        epaisseur = None
        if "h" in grandeurs or any(p[0] == "h" for p in profils):
            if not self.v["epaisseur_initiale"].get().strip():
                erreurs.append("Épaisseur h tracée : donner l'épaisseur initiale h0 (mm)")
            else:
                epaisseur = self._nombre("epaisseur_initiale", "Épaisseur initiale h0", erreurs, float, 0,
                                         strict=True, defaut=None)
        composantes = tuple(c for c, v in self.v_composantes.items() if v.get())
        if any(Deformation.GRANDEURS[g][1] == "tenseur" for g in grandeurs) and not composantes:
            erreurs.append("Composantes : en cocher au moins une pour tracer un tenseur")

        if not erreurs:
            d = self._courant()
            infos = d.infos()
            if infos is None:
                erreurs.append(f"X3d.txt, Y3d.txt, Z3d.txt introuvables dans {d.dossier_entree}")
            else:
                hors = [n for n in images + (ref,) + bornes_carte + images_profils
                        if not -infos[0] <= n < infos[0]]
                if hors:
                    erreurs.append(f"Images hors limites : {hors} "
                                   f"({infos[0]} images : 0 à {infos[0] - 1})")
                elif bornes_carte and range(infos[0])[bornes_carte[0]] > range(infos[0])[bornes_carte[1]]:
                    erreurs.append("Cartographie : la première image doit précéder la dernière")
        if erreurs:
            messagebox.showerror("Paramètres invalides", "\n".join(erreurs), parent=self.root)
            return

        self.result = Deformation(dossier_essai=self.v["dossier_essai"].get().strip(),
                                  source=self.v["source"].get(),
                                  taille_grille=taille,
                                  interpolation=self.v["interpolation"].get(),
                                  fonction_rbf=self.v["fonction_rbf"].get() or None,
                                  lissage=lissage, voisins=voisins,
                                  masque=self.v["masque"].get(), rayon_masque=rayon,
                                  reference_deplacement=ref,
                                  epaisseur_initiale=epaisseur,
                                  inverser_z=self.SENS[self.v["sens_z"].get()],
                                  images=images, grandeurs=grandeurs, composantes=composantes,
                                  colormap=colormap,
                                  **{nom: self.v[nom].get() for nom, _ in self.CASES},
                                  profils=profils, profil_anneaux=anneaux,
                                  profil_incertitude=self.INCERTITUDES[self.v["profil_incertitude"].get()],
                                  point_axe=int(self.v["point_axe"].get()) if self.v["point_axe"].get().strip()
                                  else None,
                                  **carte)
        self.root.destroy()


def run_deformation_gui():
    """Demande les paramètres puis calcule les champs de déformation.

    Renvoie l'objet Deformation (champs dans .champs : {image : {"F": ..., "E": ...}}), ou None si annulé.
    """
    deformation = DeformationGUI().ask()
    if deformation is None:
        print("Annulé")
        return None
    print("Paramètres :", deformation.parametres())
    deformation.lancer()
    return deformation