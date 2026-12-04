"""Choix de la plage de temps gardée pour PressionUz (pression, débits et images hors plage retirés de tout).

Fenêtre tkinter avec une figure matplotlib : pression, débit volumique et débit massique du capteur en
fonction du temps (temps capteur), chacun sur son axe ; les temps des photos de l'essai sont marqués en bas.
Clic gauche = début de l'expérience, clic droit = fin ; le début et la fin peuvent aussi être tapés.
Ouverte automatiquement par pression_gui après « Lancer ».

Usage :
    from Pycaso.pression_selection_temps import choisir_plage
    res = choisir_plage(fenetre_parent, pression, t_debut, t_fin, temps_photos)
    # res = (t_debut, t_fin) (None = pas de limite), ou None si annulé
"""

import tkinter as tk
from tkinter import ttk, messagebox

import matplotlib
import numpy as np
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.figure import Figure

from Pycaso.retouche_class import _RC_SOMBRE
from Pycaso.style_gui import Style


class ChoixPlage:
    """Fenêtre de choix de [t_debut, t_fin] sur les courbes du capteur."""

    C_PRESSION, C_QV, C_QM, C_PLAGE = "#4cc9f0", "#ff5c5c", "#7bd389", "#ffd166"

    def __init__(self, parent, pression, t_debut=None, t_fin=None, temps_photos=None):
        self.parent = parent
        self.p = pression
        self.c = pression.lire_capteur()               # OSError / ValueError : gérées par choisir_plage
        t = self.c["t"]
        self.t_min, self.t_max = float(t.min()), float(t.max())
        tp = np.asarray(temps_photos if temps_photos is not None else [], dtype=float)
        self.photos = tp[np.isfinite(tp)] + pression.decalage_temps      # en temps capteur
        self.resultat = None
        self.var_debut = tk.StringVar(value="" if t_debut is None else f"{t_debut:g}")
        self.var_fin = tk.StringVar(value="" if t_fin is None else f"{t_fin:g}")

    def ouvrir(self):
        """Ouvre la fenêtre (bloquant). Renvoie (t_debut, t_fin) ou None si annulé."""
        with matplotlib.rc_context(_RC_SOMBRE):
            self.fen = Style.fenetre(self.parent, "Début et fin de l'expérience")
            self.fen.transient(self.parent)
            self.fen.grab_set()
            self._construire()
            self.fen.wait_window()
        return self.resultat

    # ----- construction -----

    def _construire(self):
        fen = self.fen
        fen.columnconfigure(0, weight=1)
        fen.rowconfigure(0, weight=1)
        self.fig = Figure(figsize=(11, 6), layout="constrained")
        ax = self.ax = self.fig.add_subplot(111)
        noms = self.c.get("noms", {})
        t = self.c["t"]
        courbes = ax.plot(t, self.c["pression"], c=self.C_PRESSION, lw=1.2,
                          label=f"{noms.get('pression', 'Pression')} ({self.p.unite_pression})")
        ax.set_ylabel(courbes[0].get_label(), color=self.C_PRESSION)
        ax.tick_params(axis="y", colors=self.C_PRESSION)
        ax.set_xlabel("temps capteur (s)")
        ax.grid(alpha=0.3)
        decal = 0
        for cle, defaut, couleur in (("debit_volumique", "Débit volumique", self.C_QV),
                                     ("debit_massique", "Débit massique", self.C_QM)):
            if cle not in self.c:
                continue
            a = ax.twinx()
            if decal:
                a.spines["right"].set_position(("axes", 1 + 0.09 * decal))
            decal += 1
            l = a.plot(t, self.c[cle], c=couleur, lw=1.2, label=noms.get(cle, defaut))
            a.set_ylabel(l[0].get_label(), color=couleur)
            a.tick_params(axis="y", colors=couleur)
            a.spines["right"].set_color(couleur)
            courbes += l
        if self.photos.size:                           # temps des photos : traits en bas de la figure
            courbes += ax.plot(self.photos, np.full(self.photos.size, 0.02), "|", ms=10, c="0.75",
                               transform=ax.get_xaxis_transform(), label="photos")
        ax.legend(courbes, [l.get_label() for l in courbes], loc="upper left", fontsize=9)
        ax.set_xlim(self.t_min - 0.01 * (self.t_max - self.t_min), self.t_max + 0.01 * (self.t_max - self.t_min))

        self.zone = ax.axvspan(self.t_min, self.t_max, color=self.C_PLAGE, alpha=0.15, zorder=0)
        self.lignes = [ax.axvline(self.t_min, c=self.C_PLAGE, lw=1.5), ax.axvline(self.t_max, c=self.C_PLAGE, lw=1.5)]

        self.canvas = FigureCanvasTkAgg(self.fig, master=fen)
        self.canvas.get_tk_widget().grid(row=0, column=0, sticky="nsew", padx=6, pady=6)
        barre = ttk.Frame(fen)
        barre.grid(row=1, column=0, sticky="w", padx=6)
        self.toolbar = NavigationToolbar2Tk(self.canvas, barre, pack_toolbar=False)
        self.toolbar.grid(row=0, column=0)
        self.canvas.mpl_connect("button_press_event", self.clic)

        fs = ttk.Frame(fen)
        fs.grid(row=2, column=0, sticky="w", padx=6, pady=(6, 0))
        ttk.Label(fs, text="début (s)").grid(row=0, column=0, padx=(0, 4))
        e1 = ttk.Entry(fs, textvariable=self.var_debut, width=10)
        e1.grid(row=0, column=1)
        ttk.Label(fs, text="fin (s)").grid(row=0, column=2, padx=(14, 4))
        e2 = ttk.Entry(fs, textvariable=self.var_fin, width=10)
        e2.grid(row=0, column=3)
        ttk.Button(fs, text="Tout garder", command=self.tout).grid(row=0, column=4, padx=(14, 0))
        self.lbl = ttk.Label(fs)
        self.lbl.grid(row=0, column=5, padx=(14, 0))
        for v in (self.var_debut, self.var_fin):
            v.trace_add("write", lambda *_: self._maj())
        ttk.Label(fen, foreground=Style.GRIS, wraplength=900, justify="left", text=(
            "Clic gauche = début de l'expérience, clic droit = fin (zone jaune = plage gardée). Case vide = pas "
            "de limite. Les images et les mesures hors de la plage sont retirées de toutes les courbes et du "
            "tableau. Zoom : loupe de la barre d'outils (la désactiver pour cliquer).")
        ).grid(row=3, column=0, sticky="w", padx=6)

        fb = ttk.Frame(fen)
        fb.grid(row=4, column=0, sticky="e", padx=6, pady=6)
        ttk.Button(fb, text="Annuler", command=self.fen.destroy).grid(row=0, column=0, padx=4)
        ttk.Button(fb, text="OK", command=self.valider).grid(row=0, column=1, padx=4)
        fen.bind("<Return>", lambda _e: self.valider())
        fen.bind("<Escape>", lambda _e: self.fen.destroy())
        self._maj()

    # ----- plage -----

    @staticmethod
    def _lire(var):
        """Nombre tapé, None si vide ; ValueError si illisible."""
        txt = var.get().strip().replace(",", ".")
        return float(txt) if txt else None

    def _plage(self):
        a, b = self._lire(self.var_debut), self._lire(self.var_fin)
        if a is not None and b is not None and a >= b:
            raise ValueError("début ≥ fin")
        return a, b

    def clic(self, event):
        """Clic gauche : début ; clic droit : fin (tous les axes partagent le temps)."""
        mode = getattr(self.toolbar.mode, "value", self.toolbar.mode)
        if event.inaxes is None or event.xdata is None or mode or event.button not in (1, 3):
            return
        t = min(max(float(event.xdata), self.t_min), self.t_max)
        (self.var_debut if event.button == 1 else self.var_fin).set(f"{t:.4g}")

    def tout(self):
        self.var_debut.set("")
        self.var_fin.set("")

    def _maj(self):
        try:
            a, b = self._plage()
        except ValueError as e:
            self.lbl.configure(text=f"✘ {e}", foreground=Style.ROUGE)
            return
        a_ = self.t_min if a is None else a
        b_ = self.t_max if b is None else b
        self.zone.remove()                             # axvspan : Polygon ou Rectangle selon matplotlib
        self.zone = self.ax.axvspan(a_, b_, color=self.C_PLAGE, alpha=0.15, zorder=0)
        self.lignes[0].set_xdata([a_, a_])
        self.lignes[1].set_xdata([b_, b_])
        t = self.c["t"]
        n_mes = int(((t >= a_) & (t <= b_)).sum())
        texte = f"{n_mes} / {len(t)} mesures"
        if self.photos.size:
            n_ph = int(((self.photos >= a_) & (self.photos <= b_)).sum())
            texte += f", {n_ph} / {self.photos.size} photos"
        couleur = Style.ROUGE if self.photos.size and not n_ph else Style.VERT
        self.lbl.configure(text=texte, foreground=couleur)
        self.canvas.draw_idle()

    def valider(self):
        try:
            self.resultat = self._plage()
        except ValueError as e:
            messagebox.showerror("Plage de temps", str(e), parent=self.fen)
            return
        self.fen.destroy()


def choisir_plage(parent, pression, t_debut=None, t_fin=None, temps_photos=None):
    """Ouvre la fenêtre ; renvoie (t_debut, t_fin) (None = pas de limite) ou None (annulé ou erreur)."""
    try:
        return ChoixPlage(parent, pression, t_debut, t_fin, temps_photos).ouvrir()
    except (OSError, ValueError, IndexError) as e:
        messagebox.showerror("Plage de temps", f"Lecture du capteur impossible : {e}", parent=parent)
        return None