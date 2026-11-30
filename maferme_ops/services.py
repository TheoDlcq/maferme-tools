"""Règles métier : fenêtre de commande d'un cycle et résumé par établissement."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

# Les dates de WooCommerce sont en UTC ; l'activité raisonne en heure de Paris.
PARIS = ZoneInfo("Europe/Paris")
UTC = ZoneInfo("UTC")

# Statuts WooCommerce → libellés affichés.
STATUTS = {
    "wc-pending": "En attente de paiement",
    "wc-processing": "En cours",
    "wc-on-hold": "En attente",
    "wc-completed": "Terminée",
    "wc-cancelled": "Annulée",
    "wc-refunded": "Remboursée",
    "wc-failed": "Échouée",
}
# Commandes qui ne sont ni préparées ni livrées.
STATUTS_EXCLUS = {"wc-cancelled", "wc-refunded", "wc-failed"}


def fenetre_utc(cloture_paris: datetime) -> tuple[datetime, datetime]:
    """Commandes d'un cycle : de la clôture précédente (7 jours avant) à la clôture, en UTC.

    Les dates WooCommerce (date_created_gmt) sont en UTC sans fuseau.
    """
    fin = cloture_paris.replace(tzinfo=PARIS)
    debut = fin - timedelta(days=7)
    return (debut.astimezone(UTC).replace(tzinfo=None), fin.astimezone(UTC).replace(tzinfo=None))


def preparer_commandes(brut: pd.DataFrame) -> pd.DataFrame:
    """Met les commandes en forme : montant numérique, libellé du statut, date à l'heure de Paris."""
    df = brut.copy()
    df["total"] = pd.to_numeric(df["total"]).astype(float)
    df["statut_libelle"] = df["statut"].map(STATUTS).fillna(df["statut"])
    # valide = la commande compte pour la logistique (ni annulée, ni remboursée, ni échouée).
    df["valide"] = ~df["statut"].isin(STATUTS_EXCLUS)
    df["date_creation"] = (
        pd.to_datetime(df["date_creation_utc"]).dt.tz_localize("UTC").dt.tz_convert(PARIS).dt.tz_localize(None)
    )
    return df.drop(columns="date_creation_utc")


# Statuts d'une livraison → libellés affichés.
STATUTS_LIVRAISON = {"prevue": "Prévue", "livree": "Livrée", "receptionnee": "Réceptionnée"}


def tableau_livraisons(etablissements: pd.DataFrame, livraisons: pd.DataFrame, commandes: pd.DataFrame) -> pd.DataFrame:
    """Une ligne par établissement livré dans le cycle : adresse, commandes, statut, responsable sur site."""
    resume = resume_par_etablissement(commandes)[["etablissement", "commandes", "montant"]]
    df = (
        livraisons.merge(etablissements, on="etablissement_id", how="left")
        .merge(resume, on="etablissement", how="left")
        .fillna({"commandes": 0, "montant": 0.0})
    )
    df["commandes"] = df["commandes"].astype(int)
    df["statut"] = df["statut"].map(STATUTS_LIVRAISON).fillna(df["statut"])
    colonnes = ["livraison_id", "entreprise", "etablissement", "adresse", "commandes", "montant", "statut",
                "responsable_id", "responsable"]
    return df[colonnes].sort_values(["entreprise", "etablissement"]).reset_index(drop=True)


def resume_par_etablissement(commandes: pd.DataFrame) -> pd.DataFrame:
    """Commandes valides, salariés et montant par établissement."""
    valides = commandes[commandes["valide"]]
    return (
        valides.groupby(["entreprise", "etablissement"])
        .agg(commandes=("commande", "count"), salaries=("client_id", "nunique"), montant=("total", "sum"))
        .reset_index()
        .sort_values(["entreprise", "etablissement"])
        .reset_index(drop=True)
    )


# Regroupe les paniers dont on ne connaît pas encore le contenu.
SANS_PRODUCTEUR = "Paniers (composition à définir)"


def compositions_du_cycle(compositions: pd.DataFrame, cycle_id: int) -> dict[str, pd.DataFrame]:
    """Composition de chaque panier pour un cycle : celle du cycle si elle existe, sinon celle par défaut."""
    resultat = {}
    for panier, lignes in compositions.groupby("panier_sku"):
        propre = lignes[lignes["cycle_id"] == cycle_id]
        defaut = lignes[lignes["cycle_id"].isna()]
        choisie = propre if not propre.empty else defaut
        if not choisie.empty:
            resultat[panier] = choisie[["composant_sku", "quantite"]].reset_index(drop=True)
    return resultat


def valider_composition(composants: list[tuple[str, float]], panier_sku: str) -> None:
    """Refuse une composition vide, avec doublon, quantité nulle ou qui contient le panier lui-même."""
    if not composants:
        raise ValueError("La composition doit contenir au moins un produit.")
    skus = [sku for sku, _ in composants]
    if len(set(skus)) != len(skus):
        raise ValueError("Un même produit apparaît deux fois.")
    if panier_sku in skus:
        raise ValueError("Un panier ne peut pas se contenir lui-même.")
    if any(not quantite or quantite <= 0 for _, quantite in composants):
        raise ValueError("Chaque quantité doit être supérieure à zéro.")


def produits_commandes(
    lignes: pd.DataFrame, articles: pd.DataFrame, compositions: dict[str, pd.DataFrame] | None = None
) -> pd.DataFrame:
    """Quantités à commander par producteur et par produit.

    Les formats sont additionnés dans l'unité du produit (Poires 3 × 1 kg + 3 × 5 kg = 18 kg) et
    chaque panier composé est remplacé par ses produits (2 paniers × 1 kg de navets = 2 kg).
    """
    colonnes = ["producteur", "produit", "formats", "quantite", "unite", "commandes"]
    if lignes.empty:
        return pd.DataFrame(columns=colonnes)
    compositions = compositions or {}

    # 1. Chaque ligne vendue : quantité totale = nombre d'articles × quantité par article (ex. 3 × 0,25 kg).
    df = lignes.merge(articles, on="article_id", how="left")
    df["vendus"] = pd.to_numeric(df["quantite"]).astype(float)
    df["vendu"] = df["article"]
    df["quantite_totale"] = df["vendus"] * pd.to_numeric(df["quantite_unite"]).astype(float)

    # 2. Les paniers composés sont remplacés par leurs produits, chacun chez son producteur.
    catalogue = articles.dropna(subset=["sku"]).drop_duplicates("sku").set_index("sku")
    composes = df["sku"].isin(list(compositions))
    eclates = []
    for ligne in df[composes].itertuples():
        for composant in compositions[ligne.sku].itertuples():
            connu = composant.composant_sku in catalogue.index
            info = catalogue.loc[composant.composant_sku] if connu else None
            eclates.append({
                "commande": ligne.commande,
                "producteur": info["producteur"] if connu else None,
                "produit": info["produit"] if connu else f"{composant.composant_sku} (référence inconnue)",
                "unite": info["unite"] if connu else "?",
                "vendu": ligne.article,
                "vendus": ligne.vendus,
                "quantite_totale": ligne.vendus * float(composant.quantite),
            })

    # 3. On garde les lignes normales + les produits issus des paniers.
    champs = ["commande", "producteur", "produit", "unite", "vendu", "vendus", "quantite_totale"]
    df = pd.concat([df.loc[~composes, champs], pd.DataFrame(eclates, columns=champs)], ignore_index=True)
    df["producteur"] = df["producteur"].fillna(SANS_PRODUCTEUR)

    # 4. Texte « 3 × Poires - 1 kg, 3 × Poires - 5 kg » pour savoir d'où vient la quantité.
    formats = (
        df.groupby(["producteur", "produit", "unite", "vendu"])["vendus"].sum().reset_index()
        .assign(libelle=lambda f: f["vendus"].map("{:g}".format) + " × " + f["vendu"])
        .groupby(["producteur", "produit", "unite"])["libelle"].agg(", ".join)
    )
    # 5. Total par producteur et par produit.
    total = (
        df.groupby(["producteur", "produit", "unite"])
        .agg(quantite=("quantite_totale", "sum"), commandes=("commande", "nunique"))
    )
    resultat = total.join(formats.rename("formats")).reset_index()
    resultat["quantite"] = resultat["quantite"].round(3)
    return resultat[colonnes].sort_values(["producteur", "produit"]).reset_index(drop=True)


# Statuts de remise (valeur en base → libellé affiché).
REMISES = {"a_remettre": "À remettre", "remise": "Remise", "non_recuperee": "Non récupérée"}


def liste_de_remise(commandes: pd.DataFrame, remises: pd.DataFrame, lignes: pd.DataFrame, articles: pd.DataFrame) -> pd.DataFrame:
    """Une ligne par commande valide d'un établissement : salarié, articles à remettre et statut de remise."""
    colonnes = ["commande", "client", "articles", "statut", "remise_le", "membre", "commentaire"]
    valides = commandes[commandes["valide"]][["commande", "client"]]
    if valides.empty:
        return pd.DataFrame(columns=colonnes)
    # Résumé du contenu de chaque commande : « 2 × Panier d’automne, 1 × Ail – 250g ».
    contenu = (
        lignes.merge(articles[["article_id", "article"]], on="article_id", how="left")
        .assign(libelle=lambda d: pd.to_numeric(d["quantite"]).map("{:g}".format) + " × " + d["article"])
        .groupby("commande")["libelle"].agg(", ".join)
        .rename("articles")
    )
    df = valides.merge(remises, on="commande", how="left").join(contenu, on="commande")
    # Sans remise enregistrée, la commande est « à remettre ».
    df["statut"] = df["statut_remise"].fillna("a_remettre").map(REMISES)
    return df[colonnes].sort_values("client").reset_index(drop=True)
