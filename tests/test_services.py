from datetime import datetime

import pandas as pd
import pytest

from maferme_ops.config import ErreurConfiguration, charger_configuration
from maferme_ops.services import fenetre_utc, preparer_commandes, resume_par_etablissement


def test_fenetre_heure_hiver():
    assert fenetre_utc(datetime(2026, 12, 2, 12, 0)) == (datetime(2026, 11, 25, 11, 0), datetime(2026, 12, 2, 11, 0))


def test_fenetre_heure_ete():
    assert fenetre_utc(datetime(2026, 6, 3, 12, 0)) == (datetime(2026, 5, 27, 10, 0), datetime(2026, 6, 3, 10, 0))


def test_resume_exclut_les_remboursees():
    brut = pd.DataFrame(
        [
            (1, "2026-11-30 08:00:00", "wc-processing", "10.00", 7, "Anne B", "KPMG", "14", "KPMG Lyon"),
            (2, "2026-11-30 09:00:00", "wc-processing", "5.50", 7, "Anne B", "KPMG", "14", "KPMG Lyon"),
            (3, "2026-11-30 10:00:00", "wc-refunded", "20.00", 8, "Paul C", "KPMG", "14", "KPMG Lyon"),
            (4, "2026-11-30 11:00:00", "wc-pending", "3.00", 9, "Léa D", "Exceliances", "16", "Exceliances Lyon"),
        ],
        columns=["commande", "date_creation_utc", "statut", "total", "client_id", "client", "entreprise",
                 "etablissement_id", "etablissement"],
    )
    commandes = preparer_commandes(brut)
    assert commandes.loc[2, "statut_libelle"] == "Remboursée" and not commandes.loc[2, "valide"]
    assert str(commandes.loc[0, "date_creation"]) == "2026-11-30 09:00:00"

    resume = resume_par_etablissement(commandes).set_index("etablissement")
    assert resume.loc["KPMG Lyon", ["commandes", "salaries", "montant"]].tolist() == [2, 1, 15.5]
    assert resume.loc["Exceliances Lyon", "commandes"] == 1


def test_configuration_incomplete(tmp_path, monkeypatch):
    for cle in ("HOST", "PORT", "NAME", "USER", "PASSWORD"):
        for prefixe in ("BOUTIQUE", "LOGISTIQUE"):
            monkeypatch.delenv(f"{prefixe}_DB_{cle}", raising=False)
    vide = tmp_path / ".env"
    vide.write_text("BOUTIQUE_DB_HOST=127.0.0.1\n", encoding="utf-8")
    with pytest.raises(ErreurConfiguration, match="BOUTIQUE_DB_PORT"):
        charger_configuration(vide)


def test_formats_additionnes_dans_la_meme_unite():
    from maferme_ops.services import SANS_PRODUCTEUR, produits_commandes

    articles = pd.DataFrame(
        [
            (11, 10, "Poires - 1 kg", "Poires", "FRU-POIRE-1KG", "kg", "1", "GAEC VERGER"),
            (12, 10, "Poires - 5 kg", "Poires", "FRU-POIRE-5KG", "kg", "5", "GAEC VERGER"),
            (20, 20, "6 oeufs plein air", "6 oeufs plein air", "OEU-6", "pièce", "6", "EARL PATURES"),
            (30, 30, "Panier d’automne", "Panier d’automne", "PAN-AUTOMNE", "pièce", "1", None),
        ],
        columns=["article_id", "produit_id", "article", "produit", "sku", "unite", "quantite_unite", "producteur"],
    )
    lignes = pd.DataFrame(
        [(1, 11, "2"), (2, 11, "1"), (2, 12, "3"), (3, 20, "2"), (3, 30, "1")],
        columns=["commande", "article_id", "quantite"],
    )
    resultat = produits_commandes(lignes, articles).set_index("produit")
    assert resultat.loc["Poires", "quantite"] == 18
    assert resultat.loc["Poires", "unite"] == "kg"
    assert resultat.loc["Poires", "formats"] == "3 × Poires - 1 kg, 3 × Poires - 5 kg"
    assert resultat.loc["Poires", "commandes"] == 2
    assert resultat.loc["6 oeufs plein air", "quantite"] == 12
    assert resultat.loc["Panier d’automne", "producteur"] == SANS_PRODUCTEUR


def _articles_paniers():
    return pd.DataFrame(
        [
            (1, 1, "Panier d’automne", "Panier d’automne", "PAN-AUTOMNE", "pièce", "1", None),
            (2, 2, "Navets – 1kg", "Navets – 1kg", "LEG-NAVET", "kg", "1", "EARL DECLERCQ"),
            (3, 3, "Ail – 250g", "Ail – 250g", "LEG-AIL", "kg", "0.25", "EARL DECLERCQ"),
        ],
        columns=["article_id", "produit_id", "article", "produit", "sku", "unite", "quantite_unite", "producteur"],
    )


def test_compositions_du_cycle_prioritaire_sur_le_defaut():
    from maferme_ops.services import compositions_du_cycle

    compositions = pd.DataFrame(
        [("PAN-AUTOMNE", "LEG-NAVET", None, 1), ("PAN-AUTOMNE", "LEG-AIL", 5, 0.5), ("PAN-ETE", "LEG-AIL", None, 0.25)],
        columns=["panier_sku", "composant_sku", "cycle_id", "quantite"],
    )
    du_cycle_5 = compositions_du_cycle(compositions, 5)
    assert du_cycle_5["PAN-AUTOMNE"]["composant_sku"].tolist() == ["LEG-AIL"]
    assert compositions_du_cycle(compositions, 4)["PAN-AUTOMNE"]["composant_sku"].tolist() == ["LEG-NAVET"]
    assert du_cycle_5["PAN-ETE"]["composant_sku"].tolist() == ["LEG-AIL"]


def test_paniers_decomposes_chez_les_producteurs():
    from maferme_ops.services import SANS_PRODUCTEUR, produits_commandes

    compositions = {"PAN-AUTOMNE": pd.DataFrame({"composant_sku": ["LEG-NAVET", "LEG-AIL"], "quantite": [1, 0.25]})}
    lignes = pd.DataFrame([(1, 1, "2"), (2, 1, "1"), (2, 3, "2")], columns=["commande", "article_id", "quantite"])
    resultat = produits_commandes(lignes, _articles_paniers(), compositions).set_index("produit")
    assert resultat.loc["Navets – 1kg", "quantite"] == 3
    assert resultat.loc["Ail – 250g", "quantite"] == 0.25 * 3 + 0.25 * 2
    assert resultat.loc["Ail – 250g", "formats"] == "2 × Ail – 250g, 3 × Panier d’automne"
    assert SANS_PRODUCTEUR not in set(resultat["producteur"])


@pytest.mark.parametrize(
    "composants",
    [[], [("LEG-AIL", 1), ("LEG-AIL", 2)], [("LEG-AIL", 0)], [("PAN-AUTOMNE", 1)]],
)
def test_composition_invalide(composants):
    from maferme_ops.services import valider_composition

    with pytest.raises(ValueError):
        valider_composition(composants, "PAN-AUTOMNE")


def test_liste_de_remise():
    from maferme_ops.services import liste_de_remise

    commandes = pd.DataFrame(
        {"commande": [1, 2, 3], "client": ["Zoé A", "Anne B", "Paul C"], "valide": [True, True, False]}
    )
    remises = pd.DataFrame(
        {"commande": [1], "statut_remise": ["remise"], "remise_le": [datetime(2026, 12, 3, 12, 30)],
         "membre": ["Lucas"], "commentaire": [None]}
    )
    lignes = pd.DataFrame({"commande": [1, 1, 2], "article_id": [10, 20, 10], "quantite": ["2", "1", "1"]})
    articles = pd.DataFrame({"article_id": [10, 20], "article": ["Panier d’automne", "Ail – 250g"]})
    liste = liste_de_remise(commandes, remises, lignes, articles)
    assert liste["client"].tolist() == ["Anne B", "Zoé A"]          # remboursée exclue, tri par nom
    assert liste["statut"].tolist() == ["À remettre", "Remise"]
    assert liste.loc[1, "articles"] == "2 × Panier d’automne, 1 × Ail – 250g"
    assert liste.loc[1, "membre"] == "Lucas"
