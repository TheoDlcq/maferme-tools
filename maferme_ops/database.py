"""Connexions MySQL et requêtes.

- boutique (WooCommerce) : lecture seule, garantie par le compte MySQL (droit SELECT)
  et par la session ouverte en READ ONLY ;
- logistique (maferme_ops) : lecture et écriture.
"""

from __future__ import annotations

from datetime import datetime

import pandas as pd
from sqlalchemy import URL, Engine, create_engine, text

from maferme_ops.config import Base


# ---------------------------------------------------------------- Connexion


def creer_moteur(base: Base) -> Engine:
    """Crée la connexion SQLAlchemy vers une base MySQL."""
    connect_args = {"connect_timeout": 10}
    # Pour la boutique : MySQL refusera toute écriture pendant la session.
    if base.lecture_seule:
        connect_args["init_command"] = "SET SESSION TRANSACTION READ ONLY"
    url = URL.create(
        "mysql+pymysql",
        username=base.utilisateur,
        password=base.mot_de_passe,
        host=base.host,
        port=base.port,
        database=base.nom,
        query={"charset": "utf8mb4"},
    )
    # pool_pre_ping : reconnecte automatiquement si MySQL a fermé une connexion inactive.
    return create_engine(url, pool_pre_ping=True, pool_recycle=280, connect_args=connect_args)


def lire(moteur: Engine, sql: str, parametres: dict | None = None) -> pd.DataFrame:
    """Exécute une requête SELECT et renvoie le résultat sous forme de tableau pandas.

    Les valeurs variables passent par `parametres` (:nom dans la requête), jamais par
    concaténation : cela protège des injections SQL.
    """
    with moteur.connect() as connexion:
        resultat = connexion.execute(text(sql), parametres or {})
        return pd.DataFrame(resultat.fetchall(), columns=list(resultat.keys()))


# ------------------------------------------------------- Base logistique


def cycles(logistique: Engine) -> pd.DataFrame:
    """Les jeudis de livraison et leur clôture (mercredi 12 h)."""
    return lire(logistique, "SELECT id, date_livraison, cloture, statut FROM cycles ORDER BY date_livraison")


# ------------------------------------------------- Boutique WooCommerce


def etablissements(boutique: Engine) -> pd.DataFrame:
    """Établissements (lieux de livraison) avec leur entreprise et leur adresse complète.

    WordPress range chaque information dans une ligne de wp_postmeta : les MAX(CASE ...)
    les remettent en colonnes (adresse, code postal, ville).
    """
    sql = """
        SELECT
            e.ID AS etablissement_id,
            e.post_title AS etablissement,
            p.post_title AS entreprise,
            CONCAT_WS(', ',
                MAX(CASE WHEN m.meta_key = '_mfd_adresse' THEN m.meta_value END),
                CONCAT_WS(' ',
                    MAX(CASE WHEN m.meta_key = '_mfd_code_postal' THEN m.meta_value END),
                    MAX(CASE WHEN m.meta_key = '_mfd_ville' THEN m.meta_value END))) AS adresse
        FROM wp_posts e
        JOIN wp_posts p ON p.ID = e.post_parent
        LEFT JOIN wp_postmeta m ON m.post_id = e.ID
        WHERE e.post_type = 'mfd_etablissement' AND e.post_status = 'publish'
        GROUP BY e.ID, e.post_title, p.post_title
        ORDER BY p.post_title, e.post_title
    """
    return lire(boutique, sql)


def membres(logistique: Engine) -> pd.DataFrame:
    """Les membres de l'équipe Ma Ferme."""
    return lire(logistique, "SELECT id, nom FROM membres_equipe ORDER BY nom")


def livraisons(logistique: Engine, cycle_id: int) -> pd.DataFrame:
    """Les livraisons d'un cycle (une par établissement) et la personne assignée sur site."""
    sql = """
        SELECT l.id AS livraison_id, l.etablissement_id, l.statut, l.responsable_id, m.nom AS responsable
        FROM livraisons l
        LEFT JOIN membres_equipe m ON m.id = l.responsable_id
        WHERE l.cycle_id = :cycle
    """
    return lire(logistique, sql, {"cycle": cycle_id})


def assigner_responsable(logistique: Engine, livraison_id: int, membre_id: int | None) -> None:
    """Enregistre la personne assignée sur site pour une livraison (None = personne)."""
    with logistique.begin() as connexion:
        connexion.execute(
            text("UPDATE livraisons SET responsable_id = :membre WHERE id = :livraison"),
            {"membre": membre_id, "livraison": livraison_id},
        )


def articles(boutique: Engine) -> pd.DataFrame:
    """Produits et formats vendus, avec unité, quantité par article et producteur (celui du produit parent)."""
    sql = """
        SELECT
            a.ID AS article_id,
            IF(a.post_type = 'product_variation', a.post_parent, a.ID) AS produit_id,
            a.post_title AS article,
            IF(a.post_type = 'product_variation', p.post_title, a.post_title) AS produit,
            l.sku,
            MAX(CASE WHEN m.meta_key = '_mfd_unite' THEN m.meta_value END) AS unite,
            MAX(CASE WHEN m.meta_key = '_mfd_quantite' THEN m.meta_value END) AS quantite_unite,
            pr.post_title AS producteur
        FROM wp_posts a
        LEFT JOIN wp_posts p ON p.ID = a.post_parent AND a.post_type = 'product_variation'
        LEFT JOIN wp_wc_product_meta_lookup l ON l.product_id = a.ID
        LEFT JOIN wp_postmeta m ON m.post_id = a.ID AND m.meta_key IN ('_mfd_unite', '_mfd_quantite')
        LEFT JOIN wp_postmeta mp ON mp.post_id = IF(a.post_type = 'product_variation', a.post_parent, a.ID)
             AND mp.meta_key = '_mfd_producteur_id'
        LEFT JOIN wp_posts pr ON pr.ID = mp.meta_value AND pr.post_type = 'mfd_producteur'
        WHERE a.post_type IN ('product', 'product_variation')
        GROUP BY a.ID, a.post_type, a.post_parent, a.post_title, p.post_title, l.sku, pr.post_title
    """
    return lire(boutique, sql)


def lignes(boutique: Engine, commande_ids: list[int]) -> pd.DataFrame:
    """Lignes produit des commandes : article commandé (format s'il y en a un) et quantité."""
    colonnes = ["commande", "article_id", "quantite"]
    if not commande_ids:
        return pd.DataFrame(columns=colonnes)
    # Un paramètre par commande (:c0, :c1…) : la liste n'est jamais collée dans le SQL.
    noms = {f"c{i}": int(c) for i, c in enumerate(commande_ids)}
    sql = f"""
        SELECT
            oi.order_id AS commande,
            MAX(CASE WHEN im.meta_key = '_variation_id' AND im.meta_value > 0 THEN im.meta_value END) AS variation_id,
            MAX(CASE WHEN im.meta_key = '_product_id' THEN im.meta_value END) AS produit_id,
            MAX(CASE WHEN im.meta_key = '_qty' THEN im.meta_value END) AS quantite
        FROM wp_woocommerce_order_items oi
        JOIN wp_woocommerce_order_itemmeta im ON im.order_item_id = oi.order_item_id
             AND im.meta_key IN ('_product_id', '_variation_id', '_qty')
        WHERE oi.order_item_type = 'line_item'
          AND oi.order_id IN ({", ".join(":" + n for n in noms)})
        GROUP BY oi.order_item_id, oi.order_id
    """
    df = lire(boutique, sql, noms)
    # L'article est le format (variation) s'il y en a un, sinon le produit lui-même.
    df["article_id"] = df["variation_id"].fillna(df["produit_id"]).astype(int)
    return df[colonnes]


def commandes(boutique: Engine, debut_utc: datetime, fin_utc: datetime) -> pd.DataFrame:
    """Commandes créées dans [debut_utc, fin_utc[, avec leur client et leur établissement."""
    sql = """
        SELECT
            o.id AS commande,
            o.date_created_gmt AS date_creation_utc,
            o.status AS statut,
            o.total_amount AS total,
            o.customer_id AS client_id,
            CONCAT(a.first_name, ' ', a.last_name) AS client,
            MAX(CASE WHEN m.meta_key = '_mfd_entreprise_nom' THEN m.meta_value END) AS entreprise,
            MAX(CASE WHEN m.meta_key = '_mfd_etablissement_id' THEN m.meta_value END) AS etablissement_id,
            MAX(CASE WHEN m.meta_key = '_mfd_etablissement_nom' THEN m.meta_value END) AS etablissement
        FROM wp_wc_orders o
        LEFT JOIN wp_wc_order_addresses a ON a.order_id = o.id AND a.address_type = 'billing'
        LEFT JOIN wp_wc_orders_meta m ON m.order_id = o.id
             AND m.meta_key IN ('_mfd_entreprise_nom', '_mfd_etablissement_id', '_mfd_etablissement_nom')
        WHERE o.type = 'shop_order'
          AND o.date_created_gmt >= :debut AND o.date_created_gmt < :fin
        GROUP BY o.id, o.date_created_gmt, o.status, o.total_amount, o.customer_id, a.first_name, a.last_name
        ORDER BY o.date_created_gmt
    """
    return lire(boutique, sql, {"debut": debut_utc, "fin": fin_utc})


def compositions(logistique: Engine) -> pd.DataFrame:
    """Toutes les compositions de paniers (cycle_id vide = composition par défaut)."""
    return lire(
        logistique,
        "SELECT panier_sku, composant_sku, cycle_id, quantite FROM compositions_paniers ORDER BY panier_sku, id",
    )


def enregistrer_composition(
    logistique: Engine, panier_sku: str, cycle_id: int | None, composants: list[tuple[str, float]]
) -> None:
    """Remplace la composition d'un panier (par défaut si cycle_id est None, sinon pour ce cycle)."""
    # begin() : tout est fait dans une transaction (tout ou rien).
    with logistique.begin() as connexion:
        # <=> compare aussi les NULL : supprime bien la composition par défaut quand cycle_id est None.
        connexion.execute(
            text("DELETE FROM compositions_paniers WHERE panier_sku = :panier AND cycle_id <=> :cycle"),
            {"panier": panier_sku, "cycle": cycle_id},
        )
        for sku, quantite in composants:
            connexion.execute(
                text(
                    "INSERT INTO compositions_paniers (panier_sku, composant_sku, cycle_id, quantite) "
                    "VALUES (:panier, :sku, :cycle, :quantite)"
                ),
                {"panier": panier_sku, "sku": sku, "cycle": cycle_id, "quantite": quantite},
            )


def producteurs(boutique: Engine) -> pd.DataFrame:
    """Les producteurs et leurs coordonnées (pour les bons de commande)."""
    sql = """
        SELECT
            p.post_title AS producteur,
            MAX(CASE WHEN m.meta_key = '_mfd_contact' THEN m.meta_value END) AS contact,
            MAX(CASE WHEN m.meta_key = '_mfd_email' THEN m.meta_value END) AS email,
            MAX(CASE WHEN m.meta_key = '_mfd_telephone' THEN m.meta_value END) AS telephone,
            MAX(CASE WHEN m.meta_key = '_mfd_ville' THEN m.meta_value END) AS ville
        FROM wp_posts p
        LEFT JOIN wp_postmeta m ON m.post_id = p.ID
        WHERE p.post_type = 'mfd_producteur' AND p.post_status = 'publish'
        GROUP BY p.ID, p.post_title
        ORDER BY p.post_title
    """
    return lire(boutique, sql)


def detail_commande(boutique: Engine, commande: int) -> pd.DataFrame:
    """Articles d'une commande, tels qu'achetés par le salarié."""
    sql = """
        SELECT
            oi.order_item_name AS article,
            MAX(CASE WHEN im.meta_key = '_qty' THEN im.meta_value END) AS quantite,
            MAX(CASE WHEN im.meta_key = '_line_total' THEN im.meta_value END) AS total
        FROM wp_woocommerce_order_items oi
        JOIN wp_woocommerce_order_itemmeta im ON im.order_item_id = oi.order_item_id
             AND im.meta_key IN ('_qty', '_line_total')
        WHERE oi.order_id = :commande AND oi.order_item_type = 'line_item'
        GROUP BY oi.order_item_id, oi.order_item_name
        ORDER BY oi.order_item_id
    """
    df = lire(boutique, sql, {"commande": commande})
    df["quantite"] = pd.to_numeric(df["quantite"]).astype(float)
    df["total"] = pd.to_numeric(df["total"]).astype(float)
    return df


def remise(logistique: Engine, commande: int) -> dict | None:
    """Statut de remise d'une commande, ou None si elle n'en a pas (commande remboursée)."""
    sql = """
        SELECT r.statut, r.remise_le, m.nom AS membre, r.commentaire
        FROM remises r LEFT JOIN membres_equipe m ON m.id = r.remise_par
        WHERE r.commande_id = :commande
    """
    df = lire(logistique, sql, {"commande": commande})
    return None if df.empty else df.iloc[0].to_dict()


def creer_remises_manquantes(logistique: Engine, livraison_id: int, commande_ids: list[int]) -> None:
    """Ajoute une remise « à remettre » pour chaque commande de la livraison qui n'en a pas encore."""
    with logistique.begin() as connexion:
        for commande in commande_ids:
            connexion.execute(
                # IGNORE : si la remise existe déjà, rien n'est fait (pas de doublon).
                text("INSERT IGNORE INTO remises (livraison_id, commande_id) VALUES (:livraison, :commande)"),
                {"livraison": livraison_id, "commande": int(commande)},
            )


def remises_livraison(logistique: Engine, livraison_id: int) -> pd.DataFrame:
    """Les remises de toutes les commandes d'une livraison."""
    sql = """
        SELECT r.commande_id AS commande, r.statut AS statut_remise, r.remise_le, m.nom AS membre, r.commentaire
        FROM remises r LEFT JOIN membres_equipe m ON m.id = r.remise_par
        WHERE r.livraison_id = :livraison
    """
    return lire(logistique, sql, {"livraison": livraison_id})


def enregistrer_remise(
    logistique: Engine, commande: int, statut: str, membre_id: int | None, commentaire: str | None, quand
) -> None:
    """Statut à remettre / remise / non récupérée ; la date et le membre sont effacés si on revient à « à remettre »."""
    a_remettre = statut == "a_remettre"
    with logistique.begin() as connexion:
        connexion.execute(
            text(
                "UPDATE remises SET statut = :statut, remise_le = :quand, remise_par = :membre, "
                "commentaire = :commentaire WHERE commande_id = :commande"
            ),
            {
                "statut": statut,
                "quand": None if a_remettre else quand,
                "membre": None if a_remettre else membre_id,
                "commentaire": commentaire or None,
                "commande": commande,
            },
        )
