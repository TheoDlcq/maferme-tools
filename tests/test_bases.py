"""Tests sur les bases locales (boutique-locale doit tourner)."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from maferme_ops import database
from maferme_ops.config import charger_configuration
from maferme_ops.services import fenetre_utc, preparer_commandes


@pytest.fixture(scope="module")
def moteurs():
    configuration = charger_configuration()
    boutique = database.creer_moteur(configuration.boutique)
    logistique = database.creer_moteur(configuration.logistique)
    try:
        with boutique.connect():
            pass
    except OperationalError:
        pytest.skip("Base locale arrêtée")
    yield boutique, logistique
    boutique.dispose()
    logistique.dispose()


def test_boutique_en_lecture_seule(moteurs):
    boutique, _ = moteurs
    with boutique.connect() as c:
        assert c.execute(text("SELECT @@session.transaction_read_only")).scalar() == 1
        with pytest.raises(Exception):
            c.execute(text("UPDATE wp_options SET option_value = option_value WHERE 1 = 0"))


def test_cinq_cycles(moteurs):
    _, logistique = moteurs
    cycles = database.cycles(logistique)
    assert len(cycles) == 5
    assert cycles["statut"].tolist() == ["livre"] * 4 + ["ouvert"]


def test_commandes_du_cycle_concordent_avec_les_remises(moteurs):
    """Pour chaque cycle et établissement : commandes valides de la boutique = remises de la logistique."""
    boutique, logistique = moteurs
    remises = database.lire(logistique, """
        SELECT l.cycle_id, l.etablissement_id, COUNT(*) AS n
        FROM remises r JOIN livraisons l ON l.id = r.livraison_id
        GROUP BY l.cycle_id, l.etablissement_id""")
    attendu = {(int(r.cycle_id), int(r.etablissement_id)): int(r.n) for r in remises.itertuples()}

    obtenu = {}
    for cycle in database.cycles(logistique).itertuples():
        commandes = preparer_commandes(database.commandes(boutique, *fenetre_utc(cycle.cloture)))
        valides = commandes[commandes["valide"]]
        for etablissement, n in valides.groupby("etablissement_id").size().items():
            obtenu[(int(cycle.id), int(etablissement))] = int(n)

    assert obtenu == attendu
    assert sum(obtenu.values()) == 72


def test_cycle_ouvert(moteurs):
    boutique, logistique = moteurs
    ouvert = database.cycles(logistique).query("statut == 'ouvert'").iloc[0]
    commandes = preparer_commandes(database.commandes(boutique, *fenetre_utc(ouvert["cloture"])))
    assert commandes.groupby("etablissement").size().to_dict() == {"Exceliances Lyon": 8, "KPMG Lyon": 10}


def test_affectation_du_responsable(moteurs):
    boutique, logistique = moteurs
    ouvert = int(database.cycles(logistique).query("statut == 'ouvert'").iloc[0]["id"])
    livraison = database.livraisons(logistique, ouvert).iloc[0]
    avant = None if livraison["responsable_id"] is None or livraison["responsable_id"] != livraison["responsable_id"] else int(livraison["responsable_id"])
    membre = database.membres(logistique).iloc[0]
    try:
        database.assigner_responsable(logistique, int(livraison["livraison_id"]), int(membre["id"]))
        apres = database.livraisons(logistique, ouvert).set_index("livraison_id").loc[livraison["livraison_id"]]
        assert apres["responsable"] == membre["nom"]
    finally:
        database.assigner_responsable(logistique, int(livraison["livraison_id"]), avant)


def test_tableau_des_livraisons(moteurs):
    from maferme_ops.services import tableau_livraisons

    boutique, logistique = moteurs
    cycle = database.cycles(logistique).iloc[0]
    commandes = preparer_commandes(database.commandes(boutique, *fenetre_utc(cycle["cloture"])))
    tableau = tableau_livraisons(database.etablissements(boutique), database.livraisons(logistique, int(cycle["id"])), commandes)
    assert tableau["etablissement"].tolist() == ["Exceliances Lyon", "KPMG Lyon"]
    assert tableau["adresse"].tolist() == ["70 avenue Tony Garnier, 69007 Lyon", "51 rue de Saint-Cyr, 69009 Lyon"]
    assert set(tableau["statut"]) == {"Réceptionnée"}
    assert tableau["responsable"].notna().all()


def test_produits_commandes_du_cycle(moteurs):
    from maferme_ops.services import produits_commandes

    boutique, logistique = moteurs
    articles = database.articles(boutique)
    assert articles["unite"].notna().sum() == len(articles) - 5
    for cycle in database.cycles(logistique).itertuples():
        commandes = preparer_commandes(database.commandes(boutique, *fenetre_utc(cycle.cloture)))
        valides = commandes[commandes["valide"]]["commande"].tolist()
        lignes = database.lignes(boutique, valides)
        produits = produits_commandes(lignes, articles)
        attendu = (
            lignes.merge(articles, on="article_id")
            .eval("q = quantite.astype('float') * quantite_unite.astype('float')")["q"].sum()
        )
        assert produits["quantite"].sum() == pytest.approx(attendu)
        assert produits["unite"].notna().all()


def test_composition_de_cycle_enregistree_puis_retiree(moteurs):
    _, logistique = moteurs
    try:
        database.enregistrer_composition(logistique, "PAN-AUTOMNE", 5, [("LEG-NAVET", 2.0)])
        lignes = database.compositions(logistique).query("panier_sku == 'PAN-AUTOMNE' and cycle_id == 5")
        assert lignes[["composant_sku", "quantite"]].astype(str).values.tolist() == [["LEG-NAVET", "2.000"]]
    finally:
        database.enregistrer_composition(logistique, "PAN-AUTOMNE", 5, [])
    defaut = database.compositions(logistique).query("panier_sku == 'PAN-AUTOMNE'")
    assert defaut["cycle_id"].isna().all() and len(defaut) == 7


def test_plus_de_panier_sans_composition(moteurs):
    from maferme_ops.services import SANS_PRODUCTEUR, compositions_du_cycle, produits_commandes

    boutique, logistique = moteurs
    articles, compositions = database.articles(boutique), database.compositions(logistique)
    for cycle in database.cycles(logistique).itertuples():
        commandes = preparer_commandes(database.commandes(boutique, *fenetre_utc(cycle.cloture)))
        lignes = database.lignes(boutique, commandes[commandes["valide"]]["commande"].tolist())
        produits = produits_commandes(lignes, articles, compositions_du_cycle(compositions, cycle.id))
        assert SANS_PRODUCTEUR not in set(produits["producteur"])


def test_detail_et_remise_d_une_commande(moteurs):
    boutique, logistique = moteurs
    cycle = database.cycles(logistique).iloc[0]
    commandes = preparer_commandes(database.commandes(boutique, *fenetre_utc(cycle["cloture"])))
    for commande in commandes[commandes["valide"]].itertuples():
        detail = database.detail_commande(boutique, commande.commande)
        assert not detail.empty
        assert detail["total"].sum() == pytest.approx(commande.total)
        remise = database.remise(logistique, commande.commande)
        assert remise["statut"] in {"remise", "non_recuperee"}
        assert remise["membre"] and remise["remise_le"] is not None
    remboursees = commandes[~commandes["valide"]]["commande"].tolist()
    assert all(database.remise(logistique, c) is None for c in remboursees)


def test_coordonnees_des_producteurs(moteurs):
    boutique, _ = moteurs
    producteurs = database.producteurs(boutique)
    assert len(producteurs) == 8
    assert producteurs[["contact", "email", "telephone", "ville"]].notna().all().all()


def test_enregistrer_une_remise_puis_annuler(moteurs):
    from datetime import datetime

    _, logistique = moteurs
    ouvert = int(database.cycles(logistique).query("statut == 'ouvert'").iloc[0]["id"])
    livraison = int(database.livraisons(logistique, ouvert).iloc[0]["livraison_id"])
    commande = int(database.remises_livraison(logistique, livraison).iloc[0]["commande"])
    membre = database.membres(logistique).iloc[0]
    try:
        database.enregistrer_remise(logistique, commande, "remise", int(membre["id"]), "Test", datetime(2026, 12, 3, 12, 15))
        r = database.remise(logistique, commande)
        assert (r["statut"], r["membre"], r["commentaire"]) == ("remise", membre["nom"], "Test")
        assert r["remise_le"] == datetime(2026, 12, 3, 12, 15)
    finally:
        database.enregistrer_remise(logistique, commande, "a_remettre", None, None, None)
    r = database.remise(logistique, commande)
    assert (r["statut"], r["membre"], r["remise_le"], r["commentaire"]) == ("a_remettre", None, None, None)


def test_creation_des_remises_sans_doublon(moteurs):
    _, logistique = moteurs
    ouvert = int(database.cycles(logistique).query("statut == 'ouvert'").iloc[0]["id"])
    livraison = int(database.livraisons(logistique, ouvert).iloc[0]["livraison_id"])
    avant = database.remises_livraison(logistique, livraison)
    database.creer_remises_manquantes(logistique, livraison, avant["commande"].tolist())
    assert len(database.remises_livraison(logistique, livraison)) == len(avant)


def test_exports_sur_les_vraies_donnees(moteurs):
    from io import BytesIO

    from openpyxl import load_workbook

    from maferme_ops import exports
    from maferme_ops.services import compositions_du_cycle, liste_de_remise, produits_commandes

    boutique, logistique = moteurs
    cycle = database.cycles(logistique).query("statut == 'ouvert'").iloc[0]
    commandes = preparer_commandes(database.commandes(boutique, *fenetre_utc(cycle["cloture"])))
    valides = commandes[commandes["valide"]]["commande"].tolist()
    articles = database.articles(boutique)
    produits = produits_commandes(
        database.lignes(boutique, valides), articles,
        compositions_du_cycle(database.compositions(logistique), int(cycle["id"])),
    )
    bons = load_workbook(BytesIO(exports.bons_de_commande(produits, database.producteurs(boutique), cycle["date_livraison"])))
    assert len(bons.sheetnames) == 1 + produits["producteur"].nunique()

    livraison = database.livraisons(logistique, int(cycle["id"])).iloc[0]
    du_site = commandes[commandes["etablissement_id"].astype(int) == int(livraison["etablissement_id"])]
    liste = liste_de_remise(
        du_site, database.remises_livraison(logistique, int(livraison["livraison_id"])),
        database.lignes(boutique, du_site["commande"].tolist()), articles,
    )
    remise = load_workbook(BytesIO(exports.liste_de_remise(liste, "Site", "Adresse", None, cycle["date_livraison"])))
    assert remise.active.max_row >= len(liste) + 6
