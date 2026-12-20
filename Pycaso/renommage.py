"""Renommage des images « données GC » au format utilisé depuis le début (données de la halle CISIT).

Données GC : toutes les images d'un dossier, gauche et droite mélangées, nommées <numéro>_L.tif ou
<numéro>_R.tif (L = caméra gauche, R = caméra droite ; .tif ou .tiff, majuscules ou minuscules) :
    vues inclinées de la calibration :  003_L.tif, 003_R.tif ...
    images d'un essai               :  00002_L.tif, 00002_R.tif ...

Format de la halle : un sous-dossier par caméra.
    vues inclinées :  <dossier>/video_extenso_left/vue_003.tif  et  .../video_extenso_right/vue_003.tif
                      (même nom des deux côtés : c'est ainsi que les paires sont formées)
    images d'essai :  <dossier>/video_extenso_left/000002.tif   et  .../video_extenso_right/000002.tif
                      (numéro sur 6 chiffres en tête du nom, comme 000002__4.567.tiff ; les images GC
                      n'ont pas de temps dans leur nom)

L'extension d'origine est gardée (.tif ou .tiff, lues de la même manière). Rien n'est copié ni
supprimé : les fichiers sont déplacés. Les correspondances sont notées dans <dossier>/renommage_GC.txt,
et annuler(dossier) remet les fichiers à leur place d'origine.

Usage :
    from Pycaso.renommage import renommer_vues_gc, renommer_essai_gc, plan_renommage
    plan = plan_renommage(dossier, "vues")      # aperçu, sans rien déplacer
    renommer_vues_gc(dossier_vues)              # calibration (1_calibration)
    renommer_essai_gc(dossier_essai)            # essai (2_appariemment)
"""

import re
import time
from pathlib import Path

MOTIF_GC = re.compile(r"^(\d+)_([LR])\.(tiff?)$", re.IGNORECASE)
SOUS_DOSSIERS = {"L": "video_extenso_left", "R": "video_extenso_right"}
JOURNAL = "renommage_GC.txt"
NOMS_VUES_INCLINEES = ("Vues_inclinées", "Vues_inclinees", "vues_inclinées", "vues_inclinees")


def nom_cible(numero, extension, type_):
    """Nom au format de la halle : "vues" -> vue_003.tif ; "essai" -> 000002.tif."""
    if type_ == "vues":
        return f"vue_{numero:03d}.{extension}"
    if type_ == "essai":
        return f"{numero:06d}.{extension}"
    raise ValueError(f"type : 'vues' ou 'essai' (pas {type_!r})")


def plan_renommage(dossier, type_):
    """Ce que ferait le renommage, sans rien déplacer.

    Renvoie un dict :
      deplacements  liste de (chemin d'origine, chemin final)
      ignores       fichiers du dossier qui ne suivent pas le format GC (laissés en place)
      conflits      chemins finaux qui existent déjà, ou visés deux fois (renommage refusé)
      sans_paire    numéros présents d'un seul côté (L sans R ou l'inverse)
      deja_trie     True si rien à déplacer et les deux sous-dossiers existent déjà
    """
    d = Path(dossier)
    if not d.is_dir():
        raise FileNotFoundError(f"Dossier introuvable : {d}")
    deplacements, ignores, numeros = [], [], {"L": set(), "R": set()}
    for f in sorted(p for p in d.iterdir() if p.is_file()):
        m = MOTIF_GC.match(f.name)
        if not m:
            if f.suffix.lower() in (".tif", ".tiff"):
                ignores.append(f)
            continue
        numero, cote, ext = int(m.group(1)), m.group(2).upper(), m.group(3)
        numeros[cote].add(numero)
        deplacements.append((f, d / SOUS_DOSSIERS[cote] / nom_cible(numero, ext, type_)))
    cibles = [c for _, c in deplacements]
    conflits = sorted({c for c in cibles if c.exists() or cibles.count(c) > 1})
    sans_paire = sorted(numeros["L"] ^ numeros["R"])
    deja_trie = not deplacements and all((d / s).is_dir() for s in SOUS_DOSSIERS.values())
    return {"deplacements": deplacements, "ignores": ignores, "conflits": conflits,
            "sans_paire": sans_paire, "deja_trie": deja_trie}


def resume(plan):
    """Texte court décrivant un plan de renommage (pour l'interface)."""
    n = len(plan["deplacements"])
    if plan["deja_trie"]:
        return "déjà au format de la halle (video_extenso_left / video_extenso_right) : rien à renommer"
    if not n:
        return "aucune image au format GC (<numéro>_L.tif / <numéro>_R.tif) dans ce dossier"
    nl = sum(1 for _, c in plan["deplacements"] if c.parent.name == SOUS_DOSSIERS["L"])
    texte = f"{nl} image(s) gauche (_L) et {n - nl} droite (_R) à trier dans video_extenso_left / _right"
    if plan["sans_paire"]:
        texte += f" ; ⚠ numéro(s) d'un seul côté : {plan['sans_paire'][:10]}"
    if plan["conflits"]:
        texte += f" ; ✘ {len(plan['conflits'])} fichier(s) final(aux) existe(nt) déjà"
    if plan["ignores"]:
        texte += f" ; {len(plan['ignores'])} autre(s) image(s) laissée(s) en place"
    return texte


def renommer(dossier, type_):
    """Trie et renomme les images GC du dossier. Renvoie le plan exécuté.

    Refuse (ValueError) s'il y a un conflit : aucun fichier n'est alors déplacé.
    """
    plan = plan_renommage(dossier, type_)
    if plan["conflits"]:
        raise ValueError("Renommage refusé, ces fichiers existent déjà ou seraient écrasés :\n  "
                         + "\n  ".join(map(str, plan["conflits"][:20])))
    if not plan["deplacements"]:
        print(f"Renommage GC : {resume(plan)}", flush=True)
        return plan
    d = Path(dossier)
    for s in SOUS_DOSSIERS.values():
        (d / s).mkdir(exist_ok=True)
    with open(d / JOURNAL, "a", encoding="utf-8") as j:
        j.write(f"# {time.strftime('%Y-%m-%d %H:%M:%S')} - renommage GC ({type_}) : ancien -> nouveau\n")
        for src, dst in plan["deplacements"]:
            src.rename(dst)
            j.write(f"{src.name} -> {dst.parent.name}/{dst.name}\n")
    print(f"Renommage GC : {len(plan['deplacements'])} image(s) triée(s) dans {d} (journal : {JOURNAL})",
          flush=True)
    if plan["sans_paire"]:
        print(f"⚠ numéro(s) présent(s) d'un seul côté (ignorés par l'appariement) : {plan['sans_paire']}",
              flush=True)
    return plan


def dossier_vues_inclinees(dossier_calib):
    """Dossier des vues inclinées d'une calibration GC : <calib>/Vues_inclinées (avec ou sans accent),
    sinon à côté de calib (comme pour la halle) ; None s'il n'y en a pas."""
    d = Path(dossier_calib)
    for parent in (d, d.parent):
        for nom in NOMS_VUES_INCLINEES:
            if (parent / nom).is_dir():
                return parent / nom
    return None


def renommer_vues_gc(dossier_vues):
    """Vues inclinées de la calibration : 003_L.tif -> video_extenso_left/vue_003.tif."""
    return renommer(dossier_vues, "vues")


def renommer_essai_gc(dossier_essai):
    """Images d'un essai : 00002_R.tif -> video_extenso_right/000002.tif."""
    return renommer(dossier_essai, "essai")


def annuler(dossier):
    """Remet à leur place d'origine les fichiers déplacés (d'après renommage_GC.txt). Renvoie leur nombre."""
    d = Path(dossier)
    j = d / JOURNAL
    if not j.is_file():
        return 0
    n = 0
    for ligne in j.read_text(encoding="utf-8").splitlines():
        if ligne.startswith("#") or " -> " not in ligne:
            continue
        ancien, nouveau = ligne.split(" -> ")
        if (d / nouveau).is_file() and not (d / ancien).exists():
            (d / nouveau).rename(d / ancien)
            n += 1
    j.rename(j.with_name(f"renommage_GC_annule_{time.strftime('%Y%m%d_%H%M%S')}.txt"))
    print(f"Renommage GC annulé : {n} fichier(s) remis en place dans {d}", flush=True)
    return n