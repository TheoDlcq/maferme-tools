"""Exports Excel : bons de commande producteurs et liste de remise sur site."""

from __future__ import annotations

import re
from datetime import date
from io import BytesIO

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
        "septembre", "octobre", "novembre", "décembre"]

# Couleurs reprises du thème de l'application.
TERRACOTTA = "CB785C"
ENTETE = PatternFill("solid", fgColor="ECEBE3")
TRAIT = Side(style="thin", color="D3D2CA")
BORDURE = Border(left=TRAIT, right=TRAIT, top=TRAIT, bottom=TRAIT)


def date_longue(d: date) -> str:
    """date(2026, 12, 3) → « jeudi 3 décembre 2026 »."""
    return f"{JOURS[d.weekday()]} {d.day} {MOIS[d.month - 1]} {d.year}"


def nom_onglet(nom: str, existants: list[str]) -> str:
    """Nom d'onglet Excel valide : 31 caractères maximum, sans []:*?/\\ et unique."""
    base = re.sub(r"[\[\]:*?/\\]", "-", nom).strip()[:31] or "Feuille"
    candidat, n = base, 2
    while candidat.lower() in (e.lower() for e in existants):
        suffixe = f" ({n})"
        candidat = base[: 31 - len(suffixe)] + suffixe
        n += 1
    return candidat


def _titre(feuille: Worksheet, lignes: list[str]) -> int:
    """Écrit le titre et les sous-titres en haut de la feuille ; renvoie la ligne où commence le tableau."""
    feuille.cell(row=1, column=1, value=lignes[0]).font = Font(bold=True, size=14, color=TERRACOTTA)
    for i, texte in enumerate(lignes[1:], start=2):
        feuille.cell(row=i, column=1, value=texte).font = Font(color="555555")
    return len(lignes) + 2


def _tableau(feuille: Worksheet, debut: int, df: pd.DataFrame, colonnes: dict[str, str], hauteur: float | None = None) -> None:
    """Écrit un tableau avec en-tête coloré et bordures ; `colonnes` = {colonne du DataFrame: titre}."""
    for j, libelle in enumerate(colonnes.values(), start=1):
        cellule = feuille.cell(row=debut, column=j, value=libelle)
        cellule.font = Font(bold=True)
        cellule.fill = ENTETE
        cellule.border = BORDURE
        cellule.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for i, ligne in enumerate(df.itertuples(index=False), start=debut + 1):
        valeurs = ligne._asdict()
        for j, colonne in enumerate(colonnes, start=1):
            valeur = valeurs.get(colonne, "")
            if hasattr(valeur, "item"):
                valeur = valeur.item()
            if valeur is None or (isinstance(valeur, float) and pd.isna(valeur)):
                valeur = ""
            cellule = feuille.cell(row=i, column=j, value=valeur)
            cellule.border = BORDURE
            cellule.alignment = Alignment(vertical="center", wrap_text=True)
            if isinstance(valeur, float):
                cellule.number_format = "0.###"
        if hauteur:
            feuille.row_dimensions[i].height = hauteur
    # L'en-tête reste visible quand on fait défiler.
    feuille.freeze_panes = feuille.cell(row=debut + 1, column=1)


def _largeurs(feuille: Worksheet, largeurs: list[int]) -> None:
    """Largeur de chaque colonne, en nombre de caractères."""
    for j, largeur in enumerate(largeurs, start=1):
        feuille.column_dimensions[get_column_letter(j)].width = largeur


def _impression(feuille: Worksheet, paysage: bool = False) -> None:
    """Mise en page : tient sur la largeur d'une feuille A4."""
    feuille.page_setup.orientation = "landscape" if paysage else "portrait"
    feuille.page_setup.fitToWidth = 1
    feuille.page_setup.fitToHeight = 0
    feuille.sheet_properties.pageSetUpPr.fitToPage = True
    feuille.sheet_view.showGridLines = False


def _octets(classeur: Workbook) -> bytes:
    """Contenu du fichier Excel, prêt pour le bouton de téléchargement."""
    tampon = BytesIO()
    classeur.save(tampon)
    return tampon.getvalue()


# Colonnes d'un bon de commande producteur.
COLONNES_BON = {"produit": "Produit", "quantite": "Quantité", "unite": "Unité", "formats": "Détail (articles vendus)"}


def bons_de_commande(produits: pd.DataFrame, contacts: pd.DataFrame, livraison: date) -> bytes:
    """Une feuille « Synthèse » puis un bon de commande par producteur."""
    classeur = Workbook()
    synthese = classeur.active
    synthese.title = "Synthèse"
    resume = (
        produits.groupby("producteur").agg(produits=("produit", "nunique")).reset_index()
        .merge(contacts, on="producteur", how="left")
    )
    debut = _titre(synthese, ["Commandes producteurs", f"Pour la livraison du {date_longue(livraison)}"])
    _tableau(synthese, debut, resume, {"producteur": "Producteur", "produits": "Produits", "contact": "Contact",
                                        "email": "E-mail", "telephone": "Téléphone"})
    _largeurs(synthese, [36, 10, 22, 36, 16])
    _impression(synthese, paysage=True)

    infos = contacts.set_index("producteur") if not contacts.empty else pd.DataFrame()
    for producteur, lignes in produits.groupby("producteur", sort=True):
        feuille = classeur.create_sheet(nom_onglet(producteur, classeur.sheetnames))
        coordonnees = "Coordonnées non renseignées"
        if producteur in infos.index:
            c = infos.loc[producteur]
            coordonnees = " · ".join(str(c[k]) for k in ("contact", "email", "telephone", "ville") if pd.notna(c[k]) and c[k])
        debut = _titre(feuille, [
            f"Bon de commande — {producteur}",
            coordonnees,
            f"Pour la livraison du {date_longue(livraison)}",
        ])
        _tableau(feuille, debut, lignes, COLONNES_BON)
        _largeurs(feuille, [34, 11, 9, 70])
        _impression(feuille)
    return _octets(classeur)


def liste_de_remise(liste: pd.DataFrame, etablissement: str, adresse: str, responsable: str | None, livraison: date) -> bytes:
    """Liste à imprimer pour la personne sur site : une ligne par salarié, case à cocher et signature."""
    classeur = Workbook()
    feuille = classeur.active
    feuille.title = nom_onglet(etablissement, [])
    debut = _titre(feuille, [
        f"Remise des commandes — {etablissement}",
        adresse,
        f"Livraison du {date_longue(livraison)} · personne sur site : {responsable if pd.notna(responsable) and responsable else '................................'}",
        f"{len(liste)} commande(s)",
    ])
    # Colonnes à remplir à la main sur place : case « Remis » et signature.
    a_imprimer = liste.assign(case="☐", signature="")
    _tableau(
        feuille,
        debut,
        a_imprimer,
        {"client": "Salarié", "commande": "N°", "articles": "À remettre", "statut": "Statut", "case": "Remis",
         "signature": "Signature"},
        hauteur=32,
    )
    for ligne in range(debut + 1, debut + 1 + len(liste)):
        feuille.cell(row=ligne, column=5).alignment = Alignment(horizontal="center", vertical="center")
        feuille.cell(row=ligne, column=5).font = Font(size=14)
    _largeurs(feuille, [22, 7, 60, 14, 8, 24])
    _impression(feuille, paysage=True)
    return _octets(classeur)
