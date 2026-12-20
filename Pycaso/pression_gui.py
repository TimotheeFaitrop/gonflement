"""Interface tkinter de PressionUz : courbes Uz max = f(pression), pression et Uz max = f(temps),
pression = f(E au point de mesure, choisi sur la photo).

Usage depuis un script placé à côté du dossier Pycaso/ :
    from Pycaso.pression_gui import run_pression_gui
    run_pression_gui()

Les valeurs proposées au départ sont les valeurs par défaut de PressionUz.__init__.
"""

import os
import tkinter as tk
from pathlib import Path
from tkinter import ttk, messagebox, filedialog

from Pycaso.deformation_class import Deformation
from Pycaso.pression_selection_point import choisir_point
from Pycaso.pression_selection_temps import choisir_plage
from Pycaso.pression_class import PressionUz, temps_image
from Pycaso.reconstruction_class import Detect3D
from Pycaso.capteur_pression import nom_capteur_par_defaut
from Pycaso.style_gui import Style


# ----- outils tkinter (explorateur de dossiers ; style : Pycaso/style_gui.py) -----

_PAD = Style.PAD
_VERT, _ORANGE, _ROUGE, _GRIS = Style.VERT, Style.ORANGE, Style.ROUGE, Style.GRIS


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


class PressionGUI:
    """Fenêtre de saisie des paramètres de PressionUz."""

    CASES = [
        ("exclusions_manuelles", "Retirer les taches exclues à la main (outil de retouche)"),
        ("enregistrer_resultats", "Enregistrer le tableau (pression_uz.txt)"),
        ("enregistrer_figures", "Enregistrer les figures (.svg dans <essai>/pression/<source>)"),
        ("afficher_figures", "Afficher les figures à la fin"),
    ]
    GRAPHES_OPTIONNELS = [
        ("graphe_lambda_zz", "λzz en fonction de λxx et λyy, avec y = 1/x² (Lambda_zz.svg)"),
        ("graphe_pole", "Pression en fonction des élongations et du rayon de courbure au pôle (Pole.svg)"),
        ("graphe_courbure", "Courbure et pression au cours du temps, courbure en fonction de la pression "
                            "(Courbure_temps.svg)"),
    ]
    SENS = {"auto (dôme vers le haut)": None, "inverser": True, "garder": False}
    SEPARATEURS = {"virgule": ",", "point-virgule": ";", "tabulation": "\t", "espaces": ""}
    INTERPOLATIONS = {"linéaire (entre les 2 mesures qui encadrent)": "lineaire", "mesure la plus proche": "proche"}
    PAD = _PAD
    coord_point = None                 # {"indice", "x", "y", "auto"} du point choisi à la main, sinon None

    def __init__(self):
        self.result = None
        self.root = tk.Tk()
        self.root.title("Pression en fonction de Uz max")
        Style.appliquer(self.root)
        self.corps = Style.zone_defilante(self.root)    # page défilante
        p = PressionUz(source="-")                     # valeurs par défaut de la classe
        p.dossier_essai = _essai_recent(Detect3D.DOSSIER_PARCOURIR, p.dossier_essai)
        self.v = {
            "dossier_essai": tk.StringVar(value=p.dossier_essai),
            "source": tk.StringVar(),
            "fichier_pression": tk.StringVar(value=str(Path(p.dossier_essai)
                                                         / nom_capteur_par_defaut(p.dossier_essai))),
            "colonne_temps": tk.StringVar(value=str(p.colonne_temps)),
            "colonne_pression": tk.StringVar(value=str(p.colonne_pression)),
            "colonne_debit_volumique": tk.StringVar(value="" if p.colonne_debit_volumique is None
                                                    else str(p.colonne_debit_volumique)),
            "colonne_debit_massique": tk.StringVar(value="" if p.colonne_debit_massique is None
                                                   else str(p.colonne_debit_massique)),
            "separateur": tk.StringVar(value=next(k for k, v in self.SEPARATEURS.items() if v == p.separateur)),
            "lignes_entete": tk.StringVar(value=str(p.lignes_entete)),
            "pression_relative": tk.BooleanVar(value=p.pression_relative),
            "unite_pression": tk.StringVar(value=p.unite_pression),
            "decalage_temps": tk.StringVar(value=f"{p.decalage_temps:g}"),
            "interpolation": tk.StringVar(value=next(k for k, v in self.INTERPOLATIONS.items() if v == p.interpolation)),
            "reference_deplacement": tk.StringVar(value="" if p.reference_deplacement is None
                                                  else str(p.reference_deplacement)),
            "centile": tk.StringVar(value=f"{p.centile:g}"),
            "sens_z": tk.StringVar(value=next(k for k, v in self.SENS.items() if v == p.inverser_z)),
            "point_centre": tk.StringVar(value="" if p.point_centre is None else str(p.point_centre)),
            "taille_grille": tk.StringVar(value=str(p.taille_grille)),
            "interpolation_deformation": tk.StringVar(value=p.interpolation_deformation),
            "rayon_pole": tk.StringVar(value=f"{p.rayon_pole:g}"),
            "epaisseur_initiale": tk.StringVar(value="" if p.epaisseur_initiale is None else f"{p.epaisseur_initiale:g}"),
            "loi_courbure": tk.BooleanVar(value=p.loi_courbure),
            "pression_min_courbure": tk.StringVar(value=f"{p.pression_min_courbure:g}"),
            "cache": tk.BooleanVar(value=p.cache),
            "cache_essai_complet": tk.BooleanVar(value=p.cache_essai_complet),
        }
        self.temps_photos = []
        self.plage = (None, None)                      # dernière plage choisie (proposée si on relance)
        for nom, _ in self.CASES + self.GRAPHES_OPTIONNELS:
            self.v[nom] = tk.BooleanVar(value=bool(getattr(p, nom)))
        self._construire()
        self._fichier_auto = self.v["fichier_pression"].get()
        for k in ("dossier_essai", "source"):          # un autre essai / une autre reconstruction : point automatique
            self.v[k].trace_add("write", self._reinit_point)
        self.v["dossier_essai"].trace_add("write", self._suivre_essai)
        self.v["dossier_essai"].trace_add("write", self._maj_sources)
        for k in ("source", "fichier_pression", "colonne_temps", "colonne_pression", "separateur", "lignes_entete",
                  "decalage_temps"):
            self.v[k].trace_add("write", self._maj)
        self._maj_sources()

    def ask(self):
        """Affiche la fenêtre ; renvoie un PressionUz rempli, ou None si annulé."""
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
        ttk.Label(f, text="Dossier de l'essai").grid(row=1, column=0, sticky="w", **pad)
        l = ttk.Frame(f)
        l.grid(row=1, column=1, columnspan=2, sticky="w", **pad)
        ttk.Entry(l, textvariable=self.v["dossier_essai"], width=60).grid(row=0, column=0)
        ttk.Button(l, text="…", width=3, command=self._parcourir).grid(row=0, column=1, padx=(4, 0))
        self.cb_source = ttk.Combobox(f, textvariable=self.v["source"], state="readonly", width=20)
        self.lbl_source = self._ligne(f, 2, "Reconstruction", self.cb_source)
        self.lbl_images = ttk.Label(f, wraplength=640, justify="left")
        self.lbl_images.grid(row=3, column=0, columnspan=3, sticky="w", **pad)

        # --- Pression ---
        f = self._bloc("Capteur de pression", 1)
        ttk.Label(f, text="Fichier").grid(row=0, column=0, sticky="w", **pad)
        l = ttk.Frame(f)
        l.grid(row=0, column=1, columnspan=2, sticky="w", **pad)
        ttk.Entry(l, textvariable=self.v["fichier_pression"], width=60).grid(row=0, column=0)
        ttk.Button(l, text="…", width=3, command=self._parcourir_fichier).grid(row=0, column=1, padx=(4, 0))
        lc = ttk.Frame(f)
        lc.grid(row=1, column=0, columnspan=3, sticky="w", **pad)
        for j, (cle, lib, w) in enumerate((("colonne_temps", "colonne du temps", 5),
                                           ("colonne_pression", "colonne de la pression", 5),
                                           ("lignes_entete", "lignes d'en-tête", 5))):
            ttk.Label(lc, text=lib).grid(row=0, column=2 * j, padx=(0 if j == 0 else 14, 4))
            ttk.Entry(lc, textvariable=self.v[cle], width=w).grid(row=0, column=2 * j + 1)
        ttk.Label(lc, text="séparateur").grid(row=0, column=6, padx=(14, 4))
        ttk.Combobox(lc, textvariable=self.v["separateur"], state="readonly", values=list(self.SEPARATEURS),
                     width=12).grid(row=0, column=7)
        for j, (cle, lib) in enumerate((("colonne_debit_volumique", "colonne débit volumique"),
                                        ("colonne_debit_massique", "colonne débit massique"))):
            ttk.Label(lc, text=lib).grid(row=1, column=2 * j, padx=(0 if j == 0 else 14, 4), pady=(4, 0), sticky="w")
            ttk.Entry(lc, textvariable=self.v[cle], width=5).grid(row=1, column=2 * j + 1, pady=(4, 0))
        ttk.Label(lc, text="vide = pas tracé (figure « tout = f(temps) »)", foreground=_GRIS).grid(
            row=1, column=4, columnspan=4, sticky="w", padx=(14, 0), pady=(4, 0))
        ttk.Checkbutton(f, text="Pression relative (− première mesure du capteur)",
                        variable=self.v["pression_relative"]).grid(row=2, column=0, columnspan=2, sticky="w", **pad)
        lu = ttk.Frame(f)
        lu.grid(row=2, column=2, sticky="w", **pad)
        ttk.Label(lu, text="unité").grid(row=0, column=0, padx=(0, 4))
        ttk.Entry(lu, textvariable=self.v["unite_pression"], width=8).grid(row=0, column=1)
        lt = ttk.Frame(f)
        lt.grid(row=3, column=0, columnspan=3, sticky="w", **pad)
        ttk.Label(lt, text="décalage des horloges (s)").grid(row=0, column=0, padx=(0, 4))
        ttk.Entry(lt, textvariable=self.v["decalage_temps"], width=8).grid(row=0, column=1)
        ttk.Label(lt, text="temps capteur = temps image + décalage", foreground=_GRIS).grid(row=0, column=2, padx=(6, 14))
        ttk.Label(lt, text="pression à chaque image").grid(row=1, column=0, padx=(0, 4), pady=(4, 0), sticky="w")
        ttk.Combobox(lt, textvariable=self.v["interpolation"], state="readonly", values=list(self.INTERPOLATIONS),
                     width=40).grid(row=1, column=1, columnspan=2, sticky="w", pady=(4, 0))
        self.lbl_pression = ttk.Label(f, wraplength=640, justify="left")
        self.lbl_pression.grid(row=4, column=0, columnspan=3, sticky="w", **pad)
        ttk.Label(f, text="Début et fin de l'expérience : choisis sur la courbe du capteur après « Lancer »",
                  foreground=_GRIS).grid(row=5, column=0, columnspan=3, sticky="w", **pad)

        # --- Uz max ---
        f = self._bloc("Uz max", 2)
        self.lbl_ref = self._ligne(f, 0, "Déplacements / image",
                                   ttk.Entry(f, textvariable=self.v["reference_deplacement"], width=10), "")
        self._ligne(f, 1, "Centile", ttk.Entry(f, textvariable=self.v["centile"], width=10),
                    "100 = maximum ; 99 ou 99.5 = moins sensible à une tache isolée")
        self._ligne(f, 2, "Sens de z", ttk.Combobox(f, textvariable=self.v["sens_z"], state="readonly",
                                                     values=list(self.SENS), width=24))

        # --- Déformation au centre ---
        f = self._bloc("Déformation au centre du dôme (E de Green-Lagrange)", 3)
        self._ligne(f, 0, "Taille de la grille", ttk.Entry(f, textvariable=self.v["taille_grille"], width=10),
                    "points par côté ; E est lu au nœud le plus proche du point choisi")
        self._ligne(f, 1, "Interpolation", ttk.Combobox(f, textvariable=self.v["interpolation_deformation"],
                                                         state="readonly", values=list(Deformation.INTERPOLATIONS),
                                                         width=14),
                    "comme la déformation (fonction radiale par défaut)")
        self.lbl_point = self._ligne(f, 2, "Point de mesure",
                                     ttk.Button(f, text="Choisir sur la photo…", command=self._choisir_point), "")
        self._maj_point()
        self._ligne(f, 3, "Rayon pour la courbure (mm)", ttk.Entry(f, textvariable=self.v["rayon_pole"], width=10),
                    "taches autour du point servant à ajuster la surface ; λ, R et τ au point ; 0 = non calculés")
        self._ligne(f, 4, "Épaisseur initiale h0 (mm)",
                    ttk.Entry(f, textvariable=self.v["epaisseur_initiale"], width=10),
                    "contrainte au point de mesure τ = p R λ / (2 h0) ; vide = non calculée")
        ttk.Checkbutton(f, text="Corriger la courbure par une loi κm = κ0 + c·p^n (valeurs incohérentes remplacées)",
                        variable=self.v["loi_courbure"]).grid(row=5, column=0, columnspan=3, sticky="w", **pad)
        self._ligne(f, 6, "Pression min. pour la courbure",
                    ttk.Entry(f, textvariable=self.v["pression_min_courbure"], width=10),
                    "avec la loi : en dessous, la courbure est toujours prise sur la loi ; 0 = pas de seuil")
        ttk.Checkbutton(f, text="Réutiliser les calculs déjà faits pour ce point (cache, recalcul auto si réglages "
                                "ou taches modifiés)",
                        variable=self.v["cache"]).grid(row=7, column=0, columnspan=3, sticky="w", **pad)
        ttk.Checkbutton(f, text="Au 1er calcul d'un point, calculer tout l'essai (toute plage de temps ensuite "
                                "immédiate)",
                        variable=self.v["cache_essai_complet"]).grid(row=8, column=0, columnspan=3, sticky="w", **pad)

        # --- Résultats ---
        f = self._bloc("Résultats", 4)
        for i, (nom, lib) in enumerate(self.CASES):
            ttk.Checkbutton(f, text=lib, variable=self.v[nom]).grid(row=i, column=0, columnspan=3, sticky="w", **pad)

        # --- Graphes optionnels (décochés par défaut) ---
        f = self._bloc("Graphes optionnels", 5)
        for i, (nom, lib) in enumerate(self.GRAPHES_OPTIONNELS):
            ttk.Checkbutton(f, text=lib, variable=self.v[nom]).grid(row=i, column=0, columnspan=3, sticky="w", **pad)

        fb = ttk.Frame(self.corps)
        fb.grid(row=6, column=0, sticky="e", **pad)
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

    # ----- point de mesure -----

    def _maj_point(self, *_):
        txt = self.v["point_centre"].get().strip()
        if not txt:
            texte = "automatique : tache la plus proche du centre de la zone initiale"
        else:
            c = self.coord_point
            texte = f"tache {txt}" + (f" (x = {c['x']:.4g} mm, y = {c['y']:.4g} mm)" if c else "")
        self.lbl_point.configure(text=texte)

    def _reinit_point(self, *_):
        self.coord_point = None
        self.v["point_centre"].set("")
        self._maj_point()

    def _choisir_point(self):
        erreurs = []
        p = self._courant()
        if not (p.dossier_source / "X3d.txt").is_file():
            erreurs.append("Aucune reconstruction choisie")
        if erreurs:
            messagebox.showerror("Choix du point", "\n".join(erreurs), parent=self.root)
            return
        txt = self.v["point_centre"].get().strip()
        res = choisir_point(self.root, p, int(txt) if txt else None)
        if res is None:
            return
        self.coord_point = None if res["auto"] else res
        self.v["point_centre"].set("" if res["auto"] else str(res["indice"]))
        self._maj_point()

    def _courant(self, **kw):
        sep = self.SEPARATEURS.get(self.v["separateur"].get(), ",")
        try:
            cols = dict(colonne_temps=int(self.v["colonne_temps"].get()),
                        colonne_pression=int(self.v["colonne_pression"].get()),
                        lignes_entete=int(self.v["lignes_entete"].get()))
        except ValueError:
            cols = {}
        for cle in ("colonne_debit_volumique", "colonne_debit_massique"):
            txt = self.v[cle].get().strip()
            try:
                cols[cle] = int(txt) if txt else None
            except ValueError:
                cols[cle] = None
        try:
            dec = float(self.v["decalage_temps"].get().replace(",", "."))
        except ValueError:
            dec = 0.0
        return PressionUz(dossier_essai=self.v["dossier_essai"].get().strip() or None,
                          source=self.v["source"].get() or "-",
                          fichier_pression=self.v["fichier_pression"].get().strip() or "data_ali.txt",
                          separateur=sep, pression_relative=self.v["pression_relative"].get(),
                          unite_pression=self.v["unite_pression"].get().strip() or "mbar",
                          decalage_temps=dec, **cols, **kw)

    # ----- mises à jour en direct -----

    def _maj_sources(self, *_):
        sources = Deformation(dossier_essai=self.v["dossier_essai"].get().strip() or ".", source="-").sources_disponibles()
        self.cb_source.configure(values=sources)
        if sources and self.v["source"].get() not in sources:
            self.v["source"].set(sources[0])
        else:
            self._maj()

    def _maj(self, *_):
        p = self._courant()
        self.plage_images = None
        self.temps_photos = []
        if (p.dossier_source / "X3d.txt").is_file():
            with open(p.dossier_source / "X3d.txt") as fh:
                nb_taches = len(fh.readline().split())
                nb = 1 + sum(1 for ligne in fh if ligne.strip())
            corr = p.est_corrigee
            self.lbl_source.configure(text=f"✔ {nb} images, {nb_taches} taches"
                                           + (" (0 = état plat)" if corr else ""), foreground=_VERT)
            self.lbl_ref.configure(text="vide = 1re photo de la plage choisie ; "
                                   + ("0 = état plat, 1 = 1re photo de l'essai" if corr
                                      else "1 = 1re photo de l'essai (pas d'état plat : 0 = 1re photo)"))
            nb_photos = nb - (1 if corr else 0)
            images = p.images_essai()
            temps = [temps_image(f) for f in images[:nb_photos]]
            ok = [t for t in temps if t == t]
            self.temps_photos = ok
            if len(images) < nb_photos:
                self.lbl_images.configure(text=f"✘ {len(images)} image(s) dans video_extenso_left pour {nb_photos} "
                                               "photos dans la reconstruction", foreground=_ROUGE)
            elif not ok:
                self.lbl_images.configure(text="✘ pas de temps dans les noms des images (attendu : 000012_4.567.tiff)",
                                          foreground=_ROUGE)
            else:
                self.plage_images = (min(ok), max(ok))
                self.lbl_images.configure(text=f"✔ temps des {nb_photos} photos : {min(ok):.3g} à {max(ok):.3g} s",
                                          foreground=_VERT)
        else:
            self.lbl_source.configure(text="✘ aucune reconstruction dans cet essai", foreground=_ROUGE)
            self.lbl_images.configure(text="")
        try:
            t, pr = p.lire_pression()
            texte = f"✔ {len(t)} mesures, temps {t.min():.3g} à {t.max():.3g} s, pression {pr.min():.4g} à {pr.max():.4g}"
            if p.format_gaz:
                texte += f"  (format gaz.csv : keller_bar en {p.unite_pression}, colonnes et séparateur ignorés)"
            couleur = _VERT
            try:
                dec = float(self.v["decalage_temps"].get().replace(",", "."))
            except ValueError:
                dec = 0.0
            if self.plage_images and (self.plage_images[0] + dec < t.min() or self.plage_images[1] + dec > t.max()):
                texte += "  ⚠ des images sont hors de la plage du capteur (pression NaN)"
                couleur = _ORANGE
            self.lbl_pression.configure(text=texte, foreground=couleur)
        except (OSError, ValueError, IndexError) as e:
            msg = "fichier introuvable" if not p.chemin_pression.is_file() else f"lecture impossible ({e})"
            self.lbl_pression.configure(text=f"✘ {p.chemin_pression} : {msg}", foreground=_ROUGE)

    # ----- validation -----

    def _nombre(self, cle, nom, erreurs, type_=float, mini=None, maxi=None, defaut=0):
        try:
            x = type_(self.v[cle].get().strip().replace(",", "."))
            if (mini is not None and x < mini) or (maxi is not None and x > maxi):
                raise ValueError
            return x
        except ValueError:
            borne = "" if mini is None else f" entre {mini:g} et {maxi:g}" if maxi is not None else f" ≥ {mini:g}"
            erreurs.append(f"{nom} : {'entier' if type_ is int else 'nombre'}{borne} attendu")
            return defaut

    def _on_ok(self):
        erreurs = []
        ct = self._nombre("colonne_temps", "Colonne du temps", erreurs, int, 0)
        cp = self._nombre("colonne_pression", "Colonne de la pression", erreurs, int, 0)
        le = self._nombre("lignes_entete", "Lignes d'en-tête", erreurs, int, 0)
        ref = (self._nombre("reference_deplacement", "Image de référence", erreurs, int, defaut=None)
               if self.v["reference_deplacement"].get().strip() else None)       # vide : 1re photo de la plage
        centile = self._nombre("centile", "Centile", erreurs, float, 50, 100, defaut=100.0)
        decalage = self._nombre("decalage_temps", "Décalage des horloges", erreurs, float, defaut=0.0)
        taille = self._nombre("taille_grille", "Taille de la grille", erreurs, int, 10, defaut=100)
        rayon_pole = self._nombre("rayon_pole", "Rayon pour la courbure", erreurs, float, 0, defaut=0.0)
        h0 = (self._nombre("epaisseur_initiale", "Épaisseur initiale", erreurs, float, 1e-6, defaut=None)
              if self.v["epaisseur_initiale"].get().strip() else None)
        p_min_k = self._nombre("pression_min_courbure", "Pression min. pour la courbure", erreurs, float, 0,
                               defaut=0.0) if self.v["pression_min_courbure"].get().strip() else 0.0
        if h0 is not None and not rayon_pole > 0:
            erreurs.append("Contrainte : donner aussi un rayon pour la courbure > 0")
        debits = {}
        for cle, nom in (("colonne_debit_volumique", "Colonne du débit volumique"),
                         ("colonne_debit_massique", "Colonne du débit massique")):
            debits[cle] = (self._nombre(cle, nom, erreurs, int, 0, defaut=None)
                           if self.v[cle].get().strip() else None)
        p = self._courant()
        if not (p.dossier_source / "X3d.txt").is_file():
            erreurs.append("Aucune reconstruction choisie")
        if not erreurs:
            try:
                p.lire_pression()
            except (OSError, ValueError, IndexError) as e:
                erreurs.append(f"Fichier de pression illisible : {e}")
            if self.plage_images is None:
                erreurs.append("Temps des images introuvables (voir le bloc Essai)")
        if erreurs:
            messagebox.showerror("Paramètres invalides", "\n".join(erreurs), parent=self.root)
            return
        self.result = PressionUz(dossier_essai=self.v["dossier_essai"].get().strip(),
                                 source=self.v["source"].get(),
                                 fichier_pression=self.v["fichier_pression"].get().strip(),
                                 colonne_temps=ct, colonne_pression=cp, lignes_entete=le, **debits,
                                 separateur=self.SEPARATEURS[self.v["separateur"].get()],
                                 pression_relative=self.v["pression_relative"].get(),
                                 unite_pression=self.v["unite_pression"].get().strip() or "mbar",
                                 decalage_temps=decalage,
                                 interpolation=self.INTERPOLATIONS[self.v["interpolation"].get()],
                                 reference_deplacement=ref, centile=centile,
                                 inverser_z=self.SENS[self.v["sens_z"].get()], 
                                 point_centre=int(self.v["point_centre"].get()) if self.v["point_centre"].get().strip()
                                 else None,
                                 taille_grille=taille, rayon_pole=rayon_pole, epaisseur_initiale=h0,
                                 interpolation_deformation=self.v["interpolation_deformation"].get(),
                                 loi_courbure=self.v["loi_courbure"].get(), pression_min_courbure=p_min_k,
                                 cache=self.v["cache"].get(), cache_essai_complet=self.v["cache_essai_complet"].get(),
                                 **{nom: self.v[nom].get() for nom, _ in self.CASES + self.GRAPHES_OPTIONNELS})
        # début et fin de l'expérience, choisis sur la courbe du capteur ; Annuler : retour aux paramètres
        plage = choisir_plage(self.root, self.result, *self.plage, temps_photos=self.temps_photos)
        if plage is None:
            self.result = None
            return
        self.plage = plage
        self.result.t_debut, self.result.t_fin = plage
        self.root.destroy()


def run_pression_gui():
    """Demande les paramètres puis trace la pression en fonction de Uz max.

    Renvoie l'objet PressionUz (résultats dans .resultats), ou None si annulé.
    """
    p = PressionGUI().ask()
    if p is None:
        print("Annulé")
        return None
    print("Paramètres :", p.parametres())
    p.lancer()
    return p