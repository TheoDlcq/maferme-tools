from datetime import date
from io import BytesIO

import pandas as pd
from openpyxl import load_workbook

from maferme_ops.exports import bons_de_commande, date_longue, liste_de_remise, nom_onglet

LIVRAISON = date(2026, 12, 3)


def valeurs(feuille):
    return [v for ligne in feuille.iter_rows(values_only=True) for v in ligne if v not in (None, "")]


def test_date_longue_et_noms_d_onglets():
    assert date_longue(LIVRAISON) == "jeudi 3 décembre 2026"
    assert nom_onglet("A/B:C*?[x]", []) == "A-B-C---x-"
    long = "X" * 40
    assert len(nom_onglet(long, [])) == 31
    assert nom_onglet(long, [nom_onglet(long, [])]) != nom_onglet(long, [])


def test_bons_de_commande():
    produits = pd.DataFrame(
        [
            ("EARL DECLERCQ", "Navets – 1kg", "5 × Panier d’automne", 5.0, "kg", 4),
            ("EARL DECLERCQ", "Ail – 250g", "2 × Ail – 250g", 0.5, "kg", 2),
            ("GAEC DES VERGERS DU MONT D'OR", "Poires", "3 × Poires - 1 kg, 3 × Poires - 5 kg", 18.0, "kg", 5),
        ],
        columns=["producteur", "produit", "formats", "quantite", "unite", "commandes"],
    )
    contacts = pd.DataFrame(
        [("EARL DECLERCQ", "Marc Declercq", "earl@ferme.example", "04 65 71 10 01", "Feyzin")],
        columns=["producteur", "contact", "email", "telephone", "ville"],
    )
    classeur = load_workbook(BytesIO(bons_de_commande(produits, contacts, LIVRAISON)))
    assert classeur.sheetnames == ["Synthèse", "EARL DECLERCQ", "GAEC DES VERGERS DU MONT D'OR"]

    declercq = valeurs(classeur["EARL DECLERCQ"])
    assert "Bon de commande — EARL DECLERCQ" in declercq
    assert "Marc Declercq · earl@ferme.example · 04 65 71 10 01 · Feyzin" in declercq
    assert "Pour la livraison du jeudi 3 décembre 2026" in declercq
    assert {"Navets – 1kg", 5, "Ail – 250g", 0.5} <= set(declercq)

    verger = valeurs(classeur["GAEC DES VERGERS DU MONT D'OR"])
    assert "Coordonnées non renseignées" in verger and 18 in verger


def test_liste_de_remise():
    liste = pd.DataFrame(
        [(101, "Anne Bernard", "2 × Panier d’automne", "À remettre"), (102, "Paul Colin", "1 × Ail – 250g", "Remise")],
        columns=["commande", "client", "articles", "statut"],
    )
    classeur = load_workbook(BytesIO(liste_de_remise(liste, "KPMG Lyon", "51 rue de Saint-Cyr, 69009 Lyon", "Lucas", LIVRAISON)))
    feuille = classeur["KPMG Lyon"]
    contenu = valeurs(feuille)
    assert "Remise des commandes — KPMG Lyon" in contenu
    assert "Livraison du jeudi 3 décembre 2026 · personne sur site : Lucas" in contenu
    assert {"Anne Bernard", "Paul Colin", "2 × Panier d’automne", "Signature"} <= set(contenu)
    assert contenu.count("☐") == 2
    assert feuille.page_setup.orientation == "landscape"


def test_liste_de_remise_sans_personne_assignee():
    liste = pd.DataFrame([(101, "Anne Bernard", "1 × Ail – 250g", "À remettre")],
                         columns=["commande", "client", "articles", "statut"])
    for absent in (None, float("nan")):
        contenu = valeurs(load_workbook(BytesIO(liste_de_remise(liste, "KPMG Lyon", "Adresse", absent, LIVRAISON))).active)
        ligne = next(v for v in contenu if str(v).startswith("Livraison du"))
        assert "nan" not in ligne and "None" not in ligne
        assert ligne.endswith("................................")
