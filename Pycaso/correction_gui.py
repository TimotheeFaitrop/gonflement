"""Interface tkinter de Courbure : cartes iso-courbure (κm, κc) et contraintes de membrane (σm, σc).

Usage depuis un script placé à côté du dossier Pycaso/ :
    from Pycaso.courbure_gui import run_courbure_gui
    run_courbure_gui()

Les valeurs proposées au départ sont les valeurs par défaut de Courbure.__init__.
"""

import os
import tkinter as tk
from pathlib import Path
from tkinter import ttk, messagebox, filedialog

from matplotlib import colormaps

from Pycaso.courbure_class import Courbure
from Pycaso.deformation_class import Deformation
from Pycaso.deformation_gui import (_AIDE_IMAGES, _COLORMAPS, _choisir_images, _dossier_depart, _ecrire_images,
                                    _essai_recent, _lire_images, _parcourir_essai)
from Pycaso.pression_class import temps_image
from Pycaso.pression_selection_point import choisir_point


def _choisir_point_titre(parent, pression, indice, titre):
    """choisir_point avec un titre de fenêtre ; sans titre si pression_selection_point.py est ancien."""
    try:
        return choisir_point(parent, pression, indice, titre=titre)
    except TypeError:
        return choisir_point(parent, pression, indice)
from Pycaso.reconstruction_class import Detect3D
from Pycaso.capteur_pression import nom_capteur_par_defaut
from Pycaso.style_gui import Style

_PAD = Style.PAD
_VERT, _ORANGE, _ROUGE, _GRIS = Style.VERT, Style.ORANGE, Style.ROUGE, Style.GRIS


class CourbureGUI:
    """Fenêtre de saisie des paramètres de Courbure."""

    CASES = [
        ("exclusions_manuelles", "Retirer les taches exclues à la main (outil de retouche)"),
        ("enregistrer_champs", "Enregistrer les champs (courbure_<n>.npz) et les valeurs sur l'axe (courbure_axe.txt)"),
        ("enregistrer_figures", "Enregistrer les figures (.svg dans <essai>/courbure/<source>)"),
        ("afficher_figures", "Afficher les figures à la fin"),
    ]
    AIDE_METHODE = {
        "local": "surface du second degré ajustée en chaque point sur les taches à moins du rayon : conseillé",
        "revolution": "surface de révolution, axe libre (incliné) : iso-courbures en cercles, ni concentriques ni centrés",
        "axisymetrique": "profil de révolution, axe vertical : cercles concentriques (moyenne sur le tour)",
        "polynome": "un seul polynôme pour tout le dôme : lisse tout d'un bloc (forme globale imposée)",
        "rbf_polynome": "RBF + polynôme (Deformation) : bien plus bruité, lissage fort (≥ 10) indispensable",
        "rbf": "RBF (Deformation, comme getdef.py) : bien plus bruité, lissage fort (≥ 10) indispensable",
    }
    CENTRES = {"axe de révolution ajusté (à chaque image)": "axe", "sommet du dôme (ajusté à chaque image)": "sommet",
               "tache (choisie sur la photo)": "tache"}
    SENS = {"auto (dôme vers le haut)": None, "inverser": True, "garder": False}
    SEPARATEURS = {"virgule": ",", "point-virgule": ";", "tabulation": "\t", "espaces": ""}
    INTERPOLATIONS = {"linéaire (entre les 2 mesures qui encadrent)": "lineaire", "mesure la plus proche": "proche"}
    PAD = _PAD
    coord_axe = None                   # {"indice", "x", "y", "auto"} de la tache choisie à la main, sinon None

    def __init__(self):
        self.result = None
        self.root = tk.Tk()
        self.root.title("Courbures et contraintes de membrane")
        Style.appliquer(self.root)
        self.corps = Style.zone_defilante(self.root)    # page avec barre de défilement verticale
        c = Courbure(source="-")                        # valeurs par défaut de la classe
        c.dossier_essai = _essai_recent(Detect3D.DOSSIER_PARCOURIR, c.dossier_essai)
        fonctions = Deformation.INTERPOLATIONS
        self.v = {
            "dossier_essai": tk.StringVar(value=c.dossier_essai),
            "source": tk.StringVar(),
            "taille_grille": tk.StringVar(value=str(c.taille_grille)),
            "methode": tk.StringVar(value=c.methode),
            "degre": tk.StringVar(value=str(c.degre)),
            "rayon_local": tk.StringVar(value=f"{c.rayon_local:g}"),
            "fonction_rbf": tk.StringVar(value=c.fonction_rbf or ""),
            "lissage": tk.StringVar(value=f"{c.lissage:g}"),
            "masque": tk.StringVar(value=c.masque),
            "rayon_masque": tk.StringVar(value=f"{c.rayon_masque:g}"),
            "centre": tk.StringVar(value=next(k for k, v in self.CENTRES.items() if v == c.centre)),
            "point_axe": tk.StringVar(value="" if c.point_axe is None else str(c.point_axe)),
            "sens_z": tk.StringVar(value=next(k for k, v in self.SENS.items() if v == c.inverser_z)),
            "contraintes": tk.BooleanVar(value=c.contraintes),
            "epaisseur_initiale": tk.StringVar(value="" if c.epaisseur_initiale is None else f"{c.epaisseur_initiale:g}"),
            "fichier_pression": tk.StringVar(value=str(Path(c.dossier_essai)
                                                         / nom_capteur_par_defaut(c.dossier_essai))),
            "colonne_temps": tk.StringVar(value=str(c.colonne_temps)),
            "colonne_pression": tk.StringVar(value=str(c.colonne_pression)),
            "separateur": tk.StringVar(value=next(k for k, v in self.SEPARATEURS.items() if v == c.separateur)),
            "lignes_entete": tk.StringVar(value=str(c.lignes_entete)),
            "pression_relative": tk.BooleanVar(value=c.pression_relative),
            "unite_pression": tk.StringVar(value=c.unite_pression),
            "decalage_temps": tk.StringVar(value=f"{c.decalage_temps:g}"),
            "interpolation_pression": tk.StringVar(value=next(k for k, v in self.INTERPOLATIONS.items()
                                                              if v == c.interpolation_pression)),
            "images": tk.StringVar(value=_ecrire_images(c.images)),
            "nb_isolignes": tk.StringVar(value=str(c.nb_isolignes)),
            "pas_maillage": tk.StringVar(value=str(c.pas_maillage)),
            "colormap": tk.StringVar(value=c.colormap),
        }
        for nom, _ in self.CASES:
            self.v[nom] = tk.BooleanVar(value=bool(getattr(c, nom)))
        self._fonctions_rbf = {m: fonctions[m] for m in ("rbf", "rbf_polynome")}
        self._construire()
        self._fichier_auto = self.v["fichier_pression"].get()
        self.v["dossier_essai"].trace_add("write", self._suivre_essai)
        self.v["dossier_essai"].trace_add("write", self._maj_sources)
        for k in ("dossier_essai", "source"):          # autre essai / autre reconstruction : axe automatique
            self.v[k].trace_add("write", self._reinit_axe)
        for k in ("source", "fichier_pression", "colonne_temps", "colonne_pression", "separateur", "lignes_entete",
                  "decalage_temps"):
            self.v[k].trace_add("write", self._maj)
        self._maj_sources()
        self._maj_methode()
        self._maj_contraintes()
        self._maj_axe()

    def ask(self):
        """Affiche la fenêtre ; renvoie un Courbure rempli, ou None si annulé."""
        self.root.mainloop()
        return self.result

    # ----- construction -----

    def _bloc(self, titre, ligne):
        f = ttk.LabelFrame(self.corps, text=titre)
        f.grid(row=ligne, column=0, sticky="ew", **self.PAD)
        f.columnconfigure(2, weight=1)
        return f

    def _ligne(self, f, ligne, texte, widget, aide=""):
        ttk.Label(f, text=texte).grid(row=ligne, column=0, sticky="w", **self.PAD)
        widget.grid(row=ligne, column=1, sticky="w", **self.PAD)
        lbl = ttk.Label(f, text=aide, foreground=_GRIS)
        lbl.grid(row=ligne, column=2, sticky="w", **self.PAD)
        return lbl

    def _construire(self):
        pad = self.PAD

        # --- Essai ---
        f = self._bloc("Essai", 0)
        ttk.Label(f, text="Dossier de l'essai").grid(row=0, column=0, sticky="w", **pad)
        l = ttk.Frame(f)
        l.grid(row=0, column=1, columnspan=2, sticky="w", **pad)
        ttk.Entry(l, textvariable=self.v["dossier_essai"], width=60).grid(row=0, column=0)
        ttk.Button(l, text="…", width=3, command=self._parcourir).grid(row=0, column=1, padx=(4, 0))
        self.cb_source = ttk.Combobox(f, textvariable=self.v["source"], state="readonly", width=20)
        self.lbl_source = self._ligne(f, 1, "Reconstruction", self.cb_source)
        self.lbl_sortie = ttk.Label(f, foreground=_GRIS, wraplength=640)
        self.lbl_sortie.grid(row=2, column=0, columnspan=3, sticky="w", **pad)

        # --- Surface ---
        f = self._bloc("Surface du dôme (la courbure est une dérivée seconde : surface lissée)", 1)
        self._ligne(f, 0, "Taille de la grille", ttk.Entry(f, textvariable=self.v["taille_grille"], width=10),
                    "points par côté (grille de la déformation)")
        cb = ttk.Combobox(f, textvariable=self.v["methode"], state="readonly", values=list(Courbure.METHODES),
                          width=14)
        cb.bind("<<ComboboxSelected>>", self._maj_methode)
        self.lbl_methode = self._ligne(f, 1, "Méthode", cb)
        self.e_rayon_local = ttk.Entry(f, textvariable=self.v["rayon_local"], width=10)
        ll = ttk.Frame(f)
        self._ligne(f, 2, "Rayon local (mm)", self.e_rayon_local)
        ll.grid(row=2, column=2, sticky="w", **pad)
        ttk.Label(ll, text="local : grand = moins de bruit, plus lissé (5 à 10 mm) ;  degré du polynôme",
                  foreground=_GRIS).grid(row=0, column=0, padx=(0, 4))
        self.e_degre = ttk.Entry(ll, textvariable=self.v["degre"], width=6)
        self.e_degre.grid(row=0, column=1)
        self.cb_fonction = ttk.Combobox(f, textvariable=self.v["fonction_rbf"], state="readonly", width=14)
        lr = ttk.Frame(f)
        self._ligne(f, 3, "Fonction radiale", self.cb_fonction)
        lr.grid(row=3, column=2, sticky="w", **pad)
        ttk.Label(lr, text="lissage").grid(row=0, column=0, padx=(0, 4))
        self.e_lissage = ttk.Entry(lr, textvariable=self.v["lissage"], width=8)
        self.e_lissage.grid(row=0, column=1)
        cb = ttk.Combobox(f, textvariable=self.v["masque"], state="readonly", values=list(Deformation.MASQUES),
                          width=14)
        cb.bind("<<ComboboxSelected>>", self._maj_methode)
        self._ligne(f, 4, "Masque", cb)
        lm = ttk.Frame(f)
        lm.grid(row=4, column=2, sticky="w", **pad)
        ttk.Label(lm, text="rayon").grid(row=0, column=0, padx=(0, 4))
        self.e_rayon = ttk.Entry(lm, textvariable=self.v["rayon_masque"], width=8)
        self.e_rayon.grid(row=0, column=1)
        ttk.Label(lm, text="× demi-largeur de la zone initiale ; l'anneau du mors est retiré automatiquement",
                  foreground=_GRIS).grid(row=0, column=2, padx=(8, 0))
        cb = ttk.Combobox(f, textvariable=self.v["centre"], state="readonly", values=list(self.CENTRES), width=32)
        cb.bind("<<ComboboxSelected>>", self._maj_axe)
        self._ligne(f, 5, "Axe du dôme", cb, "κm : direction radiale depuis l'axe ; κc : direction orthoradiale")
        self.b_axe = ttk.Button(f, text="Choisir sur la photo…", command=self._choisir_axe)
        self.lbl_axe = self._ligne(f, 6, "Tache de l'axe", self.b_axe)
        self._ligne(f, 7, "Sens de z", ttk.Combobox(f, textvariable=self.v["sens_z"], state="readonly",
                                                     values=list(self.SENS), width=24))

        # --- Contraintes ---
        f = self._bloc("Contraintes de membrane : σm = p / (2 h κc),  σc = σm (2 − κm / κc)", 2)
        ttk.Checkbutton(f, text="Calculer les contraintes (pression du capteur à chaque image)",
                        variable=self.v["contraintes"], command=self._maj_contraintes).grid(
            row=0, column=0, columnspan=3, sticky="w", **pad)
        self.e_contraintes = []
        e = ttk.Entry(f, textvariable=self.v["epaisseur_initiale"], width=10)
        self.e_contraintes.append(e)
        self._ligne(f, 1, "Épaisseur initiale h0 (mm)", e,
                    "à l'image 0 ; h = h0 / J. Vide : tensions Tm, Tc (N/m) au lieu de σm, σc (MPa)")
        ttk.Label(f, text="Fichier de pression").grid(row=2, column=0, sticky="w", **pad)
        l = ttk.Frame(f)
        l.grid(row=2, column=1, columnspan=2, sticky="w", **pad)
        e = ttk.Entry(l, textvariable=self.v["fichier_pression"], width=60)
        e.grid(row=0, column=0)
        b = ttk.Button(l, text="…", width=3, command=self._parcourir_fichier)
        b.grid(row=0, column=1, padx=(4, 0))
        self.e_contraintes += [e, b]
        lc = ttk.Frame(f)
        lc.grid(row=3, column=0, columnspan=3, sticky="w", **pad)
        for j, (cle, lib) in enumerate((("colonne_temps", "colonne du temps"),
                                        ("colonne_pression", "colonne de la pression"),
                                        ("lignes_entete", "lignes d'en-tête"))):
            ttk.Label(lc, text=lib).grid(row=0, column=2 * j, padx=(0 if j == 0 else 14, 4))
            e = ttk.Entry(lc, textvariable=self.v[cle], width=5)
            e.grid(row=0, column=2 * j + 1)
            self.e_contraintes.append(e)
        ttk.Label(lc, text="séparateur").grid(row=0, column=6, padx=(14, 4))
        cb = ttk.Combobox(lc, textvariable=self.v["separateur"], state="readonly", values=list(self.SEPARATEURS),
                          width=12)
        cb.grid(row=0, column=7)
        self.e_contraintes.append(cb)
        lu = ttk.Frame(f)
        lu.grid(row=4, column=0, columnspan=3, sticky="w", **pad)
        cbx = ttk.Checkbutton(lu, text="Pression relative (− première mesure)", variable=self.v["pression_relative"])
        cbx.grid(row=0, column=0)
        ttk.Label(lu, text="unité").grid(row=0, column=1, padx=(14, 4))
        cb = ttk.Combobox(lu, textvariable=self.v["unite_pression"], state="readonly",
                          values=list(Courbure.UNITES_PRESSION), width=8)
        cb.grid(row=0, column=2)
        ttk.Label(lu, text="décalage des horloges (s)").grid(row=0, column=3, padx=(14, 4))
        e = ttk.Entry(lu, textvariable=self.v["decalage_temps"], width=8)
        e.grid(row=0, column=4)
        self.e_contraintes += [cbx, cb, e]
        cb = ttk.Combobox(f, textvariable=self.v["interpolation_pression"], state="readonly",
                          values=list(self.INTERPOLATIONS), width=40)
        self._ligne(f, 5, "Pression à chaque image", cb, "temps capteur = temps image + décalage")
        self.e_contraintes.append(cb)
        self.lbl_pression = ttk.Label(f, wraplength=640, justify="left")
        self.lbl_pression.grid(row=6, column=0, columnspan=3, sticky="w", **pad)

        # --- Images et figures ---
        f = self._bloc("Images et figures", 3)
        ttk.Label(f, text="Images à traiter").grid(row=0, column=0, sticky="w", **pad)
        li = ttk.Frame(f)
        li.grid(row=0, column=1, columnspan=2, sticky="w", **pad)
        ttk.Entry(li, textvariable=self.v["images"], width=30).grid(row=0, column=0)
        ttk.Button(li, text="Choisir…", command=self._choisir_images).grid(row=0, column=1, padx=(4, 8))
        ttk.Label(li, text=_AIDE_IMAGES, foreground=_GRIS).grid(row=0, column=2, sticky="w")
        self._ligne(f, 1, "Lignes iso-valeur", ttk.Entry(f, textvariable=self.v["nb_isolignes"], width=10),
                    "nombre de lignes par carte (annotées de leur valeur)")
        self._ligne(f, 2, "Maillage déformé", ttk.Entry(f, textvariable=self.v["pas_maillage"], width=10),
                    "une ligne de grille sur n tracée en gris")
        lm = ttk.Frame(f)
        ttk.Combobox(lm, textvariable=self.v["colormap"], values=list(_COLORMAPS), width=14).grid(row=0, column=0)
        self._ligne(f, 3, "Colormap", lm, "liste ou nom matplotlib à taper")
        for i, (nom, lib) in enumerate(self.CASES, start=4):
            ttk.Checkbutton(f, text=lib, variable=self.v[nom]).grid(row=i, column=0, columnspan=3, sticky="w", **pad)

        # --- Boutons ---
        fb = ttk.Frame(self.corps)
        fb.grid(row=4, column=0, sticky="e", **pad)
        ttk.Button(fb, text="Annuler", command=self.root.destroy).grid(row=0, column=0, **pad)
        ttk.Button(fb, text="Lancer", command=self._on_ok).grid(row=0, column=1, **pad)
        self.root.bind("<Return>", lambda _e: self._on_ok())
        self.root.bind("<Escape>", lambda _e: self.root.destroy())

    # ----- dossiers et fichiers -----

    def _parcourir(self):
        _parcourir_essai(self.root, self.v["dossier_essai"], Detect3D.DOSSIER_PARCOURIR)

    def _suivre_essai(self, *_):
        """Le fichier de pression suit le dossier de l'essai, sauf s'il a été modifié à la main.

        Fichier proposé : data_ali.txt, ou gaz.csv s'il n'y a que lui dans l'essai.
        """
        if self.v["fichier_pression"].get() == self._fichier_auto:
            dossier = self.v["dossier_essai"].get().strip() or "."
            self._fichier_auto = str(Path(dossier) / nom_capteur_par_defaut(dossier))
            self.v["fichier_pression"].set(self._fichier_auto)

    def _parcourir_fichier(self):
        actuel = Path(self.v["fichier_pression"].get().strip())
        depart = _dossier_depart(str(actuel.parent), self.v["dossier_essai"].get().strip() or ".")
        f = filedialog.askopenfilename(initialdir=depart, parent=self.root, title="Fichier du capteur de pression",
                                       filetypes=[("Texte", "*.txt *.csv *.dat"), ("Tous", "*")])
        if f:
            try:
                rel = os.path.relpath(f)
            except ValueError:                 # Windows : autre lecteur que le dossier d'exécution
                rel = ".."
            self.v["fichier_pression"].set(f if rel.startswith("..") else rel)

    def _courant(self):
        """Courbure portant l'essai, la source et la lecture du capteur saisis (pour les vérifications)."""
        try:
            cols = dict(colonne_temps=int(self.v["colonne_temps"].get()),
                        colonne_pression=int(self.v["colonne_pression"].get()),
                        lignes_entete=int(self.v["lignes_entete"].get()))
        except ValueError:
            cols = {}
        return Courbure(dossier_essai=self.v["dossier_essai"].get().strip() or None,
                        source=self.v["source"].get() or "-",
                        fichier_pression=self.v["fichier_pression"].get().strip() or "data_ali.txt",
                        separateur=self.SEPARATEURS.get(self.v["separateur"].get(), ","), contraintes=False,
                        **cols)

    # ----- mises à jour en direct -----

    def _maj_sources(self, *_):
        sources = Deformation(dossier_essai=self.v["dossier_essai"].get().strip() or ".",
                              source="-").sources_disponibles()
        self.cb_source.configure(values=sources)
        if sources and self.v["source"].get() not in sources:
            self.v["source"].set(sources[0])
        else:
            self._maj()

    def _infos(self):
        c = self._courant()
        return c, c._deformation().infos()

    def _maj(self, *_):
        c, infos = self._infos()
        self.nb_images = None
        if infos:
            self.nb_images = infos[0]
            self.lbl_source.configure(text=f"✔ {infos[0]} images, {infos[1]} taches", foreground=_VERT)
        else:
            self.lbl_source.configure(text="✘ aucune reconstruction dans cet essai : lancer d'abord la "
                                           "reconstruction 3D", foreground=_ROUGE)
        self.lbl_sortie.configure(text=f"Résultats dans : {c.dossier_sortie}")
        p = c._pression()
        try:
            t, pr = p.lire_pression()
            texte, couleur = (f"✔ {len(t)} mesures, temps {t.min():.3g} à {t.max():.3g} s, "
                              f"pression {pr.min():.4g} à {pr.max():.4g}"), _VERT
            if p.format_gaz:
                texte += f"  (format gaz.csv : keller_bar en {p.unite_pression}, colonnes et séparateur ignorés)"
            if self.nb_images:
                nb_photos = self.nb_images - (1 if p.est_corrigee else 0)
                images = p.images_essai()
                temps = [x for x in (temps_image(i) for i in images[:nb_photos]) if x == x]
                if len(images) < nb_photos or not temps:
                    texte, couleur = texte + "  ✘ temps des images introuvables (video_extenso_left)", _ROUGE
                else:
                    try:
                        dec = float(self.v["decalage_temps"].get().replace(",", "."))
                    except ValueError:
                        dec = 0.0
                    if min(temps) + dec < t.min() or max(temps) + dec > t.max():
                        texte, couleur = texte + "  ⚠ des images sont hors de la plage du capteur", _ORANGE
            self.lbl_pression.configure(text=texte, foreground=couleur)
        except (OSError, ValueError, IndexError) as e:
            msg = "fichier introuvable" if not p.chemin_pression.is_file() else f"lecture impossible ({e})"
            self.lbl_pression.configure(text=f"✘ {p.chemin_pression} : {msg}", foreground=_ROUGE)

    def _maj_methode(self, *_):
        """Active seulement les champs utiles pour la méthode et le masque choisis."""
        m = self.v["methode"].get()
        fonctions = self._fonctions_rbf.get(m, ())
        self.e_degre.configure(state="normal" if m in ("polynome", "axisymetrique", "revolution") else "disabled")
        self.e_rayon_local.configure(state="normal" if m == "local" else "disabled")
        self.cb_fonction.configure(values=list(fonctions), state="readonly" if fonctions else "disabled")
        if fonctions and self.v["fonction_rbf"].get() not in fonctions:
            self.v["fonction_rbf"].set(fonctions[0])
        self.e_lissage.configure(state="normal" if fonctions else "disabled")
        self.e_rayon.configure(state="normal" if self.v["masque"].get() == "disque" else "disabled")
        self.lbl_methode.configure(text=self.AIDE_METHODE.get(m, ""))

    def _maj_contraintes(self, *_):
        etat = "normal" if self.v["contraintes"].get() else "disabled"
        for w in self.e_contraintes:
            if isinstance(w, ttk.Combobox):
                w.configure(state="readonly" if etat == "normal" else "disabled")
            else:
                w.configure(state=etat)

    # ----- axe du dôme -----

    def _maj_axe(self, *_):
        tache = self.CENTRES[self.v["centre"].get()] == "tache"
        self.b_axe.configure(state="normal" if tache else "disabled")
        txt = self.v["point_axe"].get().strip()
        if not tache:
            texte = ("axe de la surface de révolution ajustée sur les taches, à chaque image"
                     if self.CENTRES[self.v["centre"].get()] == "axe" else
                     "point où la surface est horizontale dans le repère du mors (inclinaison retirée), à chaque image")
        elif not txt:
            texte = "automatique : tache la plus proche du centre de la zone initiale (comme le script 8)"
        else:
            c = self.coord_axe
            texte = f"tache {txt}" + (f" (x0 = {c['x']:.4g} mm, y0 = {c['y']:.4g} mm)" if c else "")
        self.lbl_axe.configure(text=texte)

    def _reinit_axe(self, *_):
        self.coord_axe = None
        self.v["point_axe"].set("")
        self._maj_axe()

    def _choisir_axe(self):
        c, infos = self._infos()
        if infos is None:
            messagebox.showerror("Axe du dôme", "Aucune reconstruction choisie", parent=self.root)
            return
        txt = self.v["point_axe"].get().strip()
        res = _choisir_point_titre(self.root, c._pression(), int(txt) if txt else None, "Choix de l'axe du dôme")
        if res is None:
            return
        self.coord_axe = None if res["auto"] else res
        self.v["point_axe"].set("" if res["auto"] else str(res["indice"]))
        self._maj_axe()

    def _choisir_images(self):
        _, infos = self._infos()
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
        degre = self._nombre("degre", "Degré du polynôme", erreurs, int, 2, defaut=6)
        rayon_local = self._nombre("rayon_local", "Rayon local", erreurs, float, 0, strict=True, defaut=5.0)
        lissage = self._nombre("lissage", "Lissage", erreurs, float, 0)
        rayon = self._nombre("rayon_masque", "Rayon du masque", erreurs, float, 0, strict=True, defaut=1.0)
        nb_iso = self._nombre("nb_isolignes", "Lignes iso-valeur", erreurs, int, 2, defaut=12)
        pas = self._nombre("pas_maillage", "Maillage déformé", erreurs, int, 1, defaut=3)
        colormap = self.v["colormap"].get().strip() or "jet"
        if colormap not in colormaps:
            erreurs.append(f"Colormap : « {colormap} » inconnue")
        contraintes = self.v["contraintes"].get()
        pression = {}
        epaisseur = None
        if contraintes:
            if self.v["epaisseur_initiale"].get().strip():
                epaisseur = self._nombre("epaisseur_initiale", "Épaisseur initiale h0", erreurs, float, 0,
                                         strict=True, defaut=None)
            pression = dict(
                fichier_pression=self.v["fichier_pression"].get().strip(),
                colonne_temps=self._nombre("colonne_temps", "Colonne du temps", erreurs, int, 0),
                colonne_pression=self._nombre("colonne_pression", "Colonne de la pression", erreurs, int, 0),
                lignes_entete=self._nombre("lignes_entete", "Lignes d'en-tête", erreurs, int, 0),
                separateur=self.SEPARATEURS[self.v["separateur"].get()],
                pression_relative=self.v["pression_relative"].get(),
                unite_pression=self.v["unite_pression"].get(),
                decalage_temps=self._nombre("decalage_temps", "Décalage des horloges", erreurs, float, defaut=0.0),
                interpolation_pression=self.INTERPOLATIONS[self.v["interpolation_pression"].get()])
        try:
            images = tuple(_lire_images(self.v["images"].get()))
            if not images:
                erreurs.append("Images à traiter : au moins une image")
        except ValueError:
            images = ()
            erreurs.append("Images : entiers ou plages a:b séparés par des virgules (ex. 0, 10:20, -1)")
        if not erreurs:
            c, infos = self._infos()
            if infos is None:
                erreurs.append(f"X3d.txt, Y3d.txt, Z3d.txt introuvables dans {c._deformation().dossier_entree}")
            else:
                hors = [n for n in images if not -infos[0] <= n < infos[0]]
                if hors:
                    erreurs.append(f"Images hors limites : {hors} ({infos[0]} images : 0 à {infos[0] - 1})")
            if contraintes and not self.lbl_pression.cget("text").startswith("✔"):
                erreurs.append("Pression : voir le message du bloc Contraintes (ou décocher le calcul des contraintes)")
        if erreurs:
            messagebox.showerror("Paramètres invalides", "\n".join(erreurs), parent=self.root)
            return

        m = self.v["methode"].get()
        try:
            self.result = Courbure(dossier_essai=self.v["dossier_essai"].get().strip(),
                                   source=self.v["source"].get(),
                                   taille_grille=taille, methode=m, degre=degre, rayon_local=rayon_local,
                                   fonction_rbf=(self.v["fonction_rbf"].get() or None)
                                   if m not in ("polynome", "local", "axisymetrique", "revolution") else None,
                                   lissage=lissage, masque=self.v["masque"].get(), rayon_masque=rayon,
                                   centre=self.CENTRES[self.v["centre"].get()],
                                   point_axe=int(self.v["point_axe"].get()) if self.v["point_axe"].get().strip()
                                   else None,
                                   inverser_z=self.SENS[self.v["sens_z"].get()],
                                   contraintes=contraintes, epaisseur_initiale=epaisseur, **pression,
                                   images=images, nb_isolignes=nb_iso, pas_maillage=pas, colormap=colormap,
                                   **{nom: self.v[nom].get() for nom, _ in self.CASES})
        except ValueError as e:
            messagebox.showerror("Paramètres invalides", str(e), parent=self.root)
            return
        self.root.destroy()


def run_courbure_gui():
    """Demande les paramètres puis calcule les courbures (et contraintes) des images choisies.

    Renvoie l'objet Courbure (champs dans .champs : {image : {"kappa_m": ..., "sigma_m": ...}}), ou None si annulé.
    """
    c = CourbureGUI().ask()
    if c is None:
        print("Annulé")
        return None
    print("Paramètres :", c.parametres())
    c.lancer()
    return c