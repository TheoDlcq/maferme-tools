"""MaFerme Ops — dashboard. Lancement : .venv/bin/streamlit run app.py"""

from datetime import datetime

import pandas as pd
import streamlit as st

from maferme_ops import database, exports
from maferme_ops.config import RACINE, charger_configuration
from maferme_ops.services import (
    PARIS,
    REMISES,
    SANS_PRODUCTEUR,
    compositions_du_cycle,
    fenetre_utc,
    liste_de_remise,
    preparer_commandes,
    produits_commandes,
    tableau_livraisons,
    valider_composition,
)

st.set_page_config(page_title="MaFerme Ops", page_icon="🥕", layout="wide")


# Connexions créées une seule fois puis réutilisées (cache Streamlit).
@st.cache_resource
def moteurs():
    configuration = charger_configuration()
    return database.creer_moteur(configuration.boutique), database.creer_moteur(configuration.logistique)


boutique, logistique = moteurs()

# ------------------------------------------------ Barre latérale : choix du cycle
# Par défaut, on affiche le cycle ouvert (la prochaine livraison).
cycles = database.cycles(logistique)
libelles = {row.id: f"Jeudi {row.date_livraison:%d/%m/%Y} · {row.statut}" for row in cycles.itertuples()}
ouverts = cycles[cycles["statut"] == "ouvert"]
defaut = ouverts["id"].iloc[0] if not ouverts.empty else cycles["id"].iloc[-1]

with st.sidebar:
    st.image(str(RACINE / "static" / "logo-maferme.png"), width="stretch")
    st.header("Cycle de livraison")
    cycle_id = st.selectbox("Jeudi de livraison", list(libelles), index=list(libelles).index(defaut),
                            format_func=libelles.get, label_visibility="collapsed")
    cycle = cycles.set_index("id").loc[cycle_id]
    st.caption(f"Commandes clôturées le mercredi {cycle['cloture']:%d/%m à %H h}")

# ------------------------------------------------ Commandes du cycle et indicateurs
# Les commandes du cycle sont celles passées dans la semaine qui précède la clôture.
debut, fin = fenetre_utc(cycle["cloture"])
commandes = preparer_commandes(database.commandes(boutique, debut, fin))
valides = commandes[commandes["valide"]]

st.title(f"Livraison du jeudi {cycle['date_livraison']:%d/%m/%Y}")

with st.container(horizontal=True):
    st.metric("Commandes", len(valides), border=True)
    st.metric("Salariés", valides["client_id"].nunique(), border=True)
    st.metric("Établissements", valides["etablissement"].nunique(), border=True)
    st.metric("Montant", f"{valides['total'].sum():,.2f} €".replace(",", " ").replace(".", ","), border=True)

# Catalogue et compositions de paniers, utilisés par plusieurs onglets.
articles = database.articles(boutique)
compositions = database.compositions(logistique)


# Fenêtre au premier plan qui affiche le détail d'une commande.
@st.dialog("Détail de la commande", width="large")
def fenetre_commande(numero: int) -> None:
    commande = commandes.set_index("commande").loc[numero]
    st.subheader(commande["client"])
    st.caption(
        f"Commande n° {numero} · {commande['entreprise']} — {commande['etablissement']} · "
        f"passée le {commande['date_creation']:%d/%m/%Y à %H:%M}"
    )
    remise = database.remise(logistique, numero)
    with st.container(horizontal=True):
        st.metric("Statut", commande["statut_libelle"], border=True)
        st.metric("Total", f"{commande['total']:.2f} €".replace(".", ","), border=True)
        st.metric("Remise", REMISES.get(remise["statut"], "—") if remise else "—", border=True)
    if remise and remise["remise_le"] is not None:
        texte = f"{REMISES[remise['statut']]} le {remise['remise_le']:%d/%m/%Y à %H:%M} par {remise['membre']}"
        if remise["commentaire"]:
            texte += f" — {remise['commentaire']}"
        (st.success if remise["statut"] == "remise" else st.warning)(texte)
    st.dataframe(
        database.detail_commande(boutique, numero),
        hide_index=True,
        width="stretch",
        column_config={
            "article": "Article",
            "quantite": st.column_config.NumberColumn("Quantité", format="%g"),
            "total": st.column_config.NumberColumn("Total", format="%.2f €"),
        },
    )


# Type des fichiers Excel téléchargés.
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

onglet_cycle, onglet_remises, onglet_producteurs, onglet_paniers = st.tabs(
    ["📦 Livraisons", "✅ Remise sur site", "🚜 Commandes producteurs", "🧺 Compositions des paniers"]
)

# ------------------------------------------------ Onglet 1 : livraisons et commandes
with onglet_cycle:
    st.subheader("Livraisons sur site")
    livraisons = tableau_livraisons(database.etablissements(boutique), database.livraisons(logistique, cycle_id), commandes)
    membres = database.membres(logistique)
    noms = membres["nom"].tolist()

    a_assigner = livraisons["responsable"].isna().sum()
    if a_assigner:
        st.warning(f"{a_assigner} livraison(s) sans personne assignée sur site.", icon="⚠️")

    # Tableau modifiable : seule la colonne « Personne sur site » peut être changée.
    edite = st.data_editor(
        livraisons,
        hide_index=True,
        width="stretch",
        disabled=["entreprise", "etablissement", "adresse", "commandes", "montant", "statut"],
        column_order=["entreprise", "etablissement", "adresse", "commandes", "montant", "statut", "responsable"],
        column_config={
            "entreprise": "Entreprise",
            "etablissement": "Établissement",
            "adresse": "Adresse de livraison",
            "commandes": "Commandes",
            "montant": st.column_config.NumberColumn("Montant", format="%.2f €"),
            "statut": "Statut",
            "responsable": st.column_config.SelectboxColumn("Personne sur site", options=noms),
        },
        key=f"livraisons-{cycle_id}",
    )

    # Le bouton n'apparaît que si une affectation a été modifiée.
    modifiees = edite[edite["responsable"].fillna("") != livraisons["responsable"].fillna("")]
    if not modifiees.empty and st.button("Enregistrer les affectations", type="primary"):
        ids = dict(zip(membres["nom"], membres["id"]))
        for ligne in modifiees.itertuples():
            database.assigner_responsable(logistique, int(ligne.livraison_id), ids.get(ligne.responsable))
        st.toast("Affectations enregistrées", icon="✅")
        st.rerun()

    # Une ligne par commande, regroupées par établissement, avec un bouton « Détail ».
    st.subheader("Commandes du cycle")
    for etablissement, du_site in commandes.sort_values(["etablissement", "client"]).groupby("etablissement"):
        with st.container(border=True):
            st.markdown(f"**{etablissement}** · {len(du_site)} commande(s)")
            for commande in du_site.itertuples():
                n, salarie, quand, statut, total, bouton = st.columns(
                    [0.6, 2.2, 1.6, 1.8, 1, 1], vertical_alignment="center"
                )
                n.write(f"n° {commande.commande}")
                salarie.write(f"**{commande.client}**")
                quand.write(f"{commande.date_creation:%d/%m %H:%M}")
                statut.write(commande.statut_libelle)
                total.write(f"{commande.total:.2f} €".replace(".", ","))
                # Le clic mémorise la commande ; la fenêtre est ouverte une seule fois après la liste.
                bouton.button(
                    "Détail",
                    key=f"detail-{commande.commande}",
                    icon="🔍",
                    width="stretch",
                    on_click=st.session_state.__setitem__,
                    args=("commande_a_ouvrir", int(commande.commande)),
                )
    a_ouvrir = st.session_state.pop("commande_a_ouvrir", None)
    if a_ouvrir is not None:
        fenetre_commande(a_ouvrir)

# ------------------------------------------------ Onglet 2 : remise des commandes sur site
with onglet_remises:
    livrees = livraisons[livraisons["commandes"] > 0]
    if livrees.empty:
        st.info("Aucune livraison pour ce cycle.")
    else:
        gauche, droite = st.columns(2)
        livraison_id = gauche.selectbox(
            "Établissement",
            livrees["livraison_id"].tolist(),
            format_func=dict(zip(livrees["livraison_id"], livrees["entreprise"] + " — " + livrees["etablissement"])).get,
        )
        livraison = livrees.set_index("livraison_id").loc[livraison_id]
        index_membre = noms.index(livraison["responsable"]) if livraison["responsable"] in noms else 0
        valideur = droite.selectbox("Membre qui valide les remises", noms, index=index_membre)
        # pd.notna : une case vide vaut NaN dans pandas (et non None).
        assignee = livraison["responsable"] if pd.notna(livraison["responsable"]) else "aucune"
        st.caption(f"📍 {livraison['adresse']} · personne assignée : {assignee}")

        # Commandes de cet établissement ; une ligne « à remettre » est créée pour les nouvelles.
        du_site = commandes[commandes["etablissement"] == livraison["etablissement"]]
        database.creer_remises_manquantes(
            logistique, int(livraison_id), du_site[du_site["valide"]]["commande"].tolist()
        )
        liste = liste_de_remise(
            du_site,
            database.remises_livraison(logistique, int(livraison_id)),
            database.lignes(boutique, du_site[du_site["valide"]]["commande"].tolist()),
            articles,
        )

        with st.container(horizontal=True):
            for libelle in REMISES.values():
                st.metric(libelle, int((liste["statut"] == libelle).sum()), border=True)

        st.download_button(
            "Télécharger la liste de remise à imprimer (Excel)",
            data=exports.liste_de_remise(
                liste, livraison["etablissement"], livraison["adresse"], livraison["responsable"], cycle["date_livraison"]
            ),
            file_name=f"remise_{livraison['etablissement'].replace(' ', '_')}_{cycle['date_livraison']:%Y-%m-%d}.xlsx",
            mime=XLSX,
            icon="📥",
            type="primary",
        )

        edite = st.data_editor(
            liste,
            hide_index=True,
            width="stretch",
            disabled=["commande", "client", "articles", "remise_le", "membre"],
            key=f"remises-{livraison_id}",
            column_config={
                "commande": "N°",
                "client": "Salarié",
                "articles": st.column_config.TextColumn("À remettre", width="large"),
                "statut": st.column_config.SelectboxColumn("Statut", options=list(REMISES.values()), required=True),
                "remise_le": st.column_config.DatetimeColumn("Le", format="DD/MM HH:mm"),
                "membre": "Par",
                "commentaire": "Commentaire",
            },
        )
        # On n'enregistre que les lignes dont le statut ou le commentaire a changé.
        changees = edite[
            (edite["statut"] != liste["statut"]) | (edite["commentaire"].fillna("") != liste["commentaire"].fillna(""))
        ]
        if not changees.empty and st.button(f"Enregistrer {len(changees)} remise(s)", type="primary"):
            codes = {v: k for k, v in REMISES.items()}
            membre_id = int(membres.set_index("nom").loc[valideur, "id"])
            maintenant = datetime.now(PARIS).replace(tzinfo=None, microsecond=0)
            for ligne in changees.itertuples():
                database.enregistrer_remise(
                    logistique, int(ligne.commande), codes[ligne.statut], membre_id, ligne.commentaire, maintenant
                )
            st.toast("Remises enregistrées", icon="✅")
            st.rerun()

# ------------------------------------------------ Onglet 3 : commandes auprès des producteurs
with onglet_producteurs:
    # Quantités par producteur : formats additionnés et paniers décomposés.
    produits = produits_commandes(
        database.lignes(boutique, valides["commande"].tolist()), articles, compositions_du_cycle(compositions, cycle_id)
    )
    if produits.empty:
        st.info("Aucun produit commandé pour ce cycle.")
    else:
        coordonnees = database.producteurs(boutique)
        contacts = coordonnees.set_index("producteur")
        if SANS_PRODUCTEUR in set(produits["producteur"]):
            st.warning("Certains paniers n'ont pas de composition : complétez l'onglet « Compositions des paniers ».")
        st.download_button(
            "Télécharger les bons de commande (Excel)",
            data=exports.bons_de_commande(
                produits[produits["producteur"] != SANS_PRODUCTEUR], coordonnees, cycle["date_livraison"]
            ),
            file_name=f"bons_de_commande_{cycle['date_livraison']:%Y-%m-%d}.xlsx",
            mime=XLSX,
            icon="📥",
            type="primary",
        )
        # Une fiche par producteur, les paniers sans composition en dernier.
        producteurs = sorted(produits["producteur"].unique(), key=lambda p: (p == SANS_PRODUCTEUR, p))
        for producteur in producteurs:
            with st.container(border=True):
                st.markdown(f"#### {producteur}")
                if producteur in contacts.index:
                    infos = contacts.loc[producteur]
                    st.caption(" · ".join(str(infos[c]) for c in ("contact", "email", "telephone", "ville") if infos[c]))
                st.dataframe(
                    produits[produits["producteur"] == producteur].drop(columns="producteur"),
                    hide_index=True,
                    width="stretch",
                    column_config={
                        "produit": "Produit",
                        "formats": "Articles vendus",
                        "quantite": st.column_config.NumberColumn("Quantité à commander", format="%g"),
                        "unite": "Unité",
                        "commandes": "Commandes",
                    },
                )

# ------------------------------------------------ Onglet 4 : compositions des paniers
with onglet_paniers:
    # Les paniers sont les produits sans producteur ; leurs composants sont les produits avec producteur.
    paniers = articles[articles["producteur"].isna() & articles["sku"].notna()].sort_values("produit")
    composants = articles[articles["producteur"].notna() & articles["unite"].notna()].sort_values("article")
    libelle_composant = {r.sku: f"{r.article} · {r.unite}" for r in composants.itertuples()}
    sku_composant = {v: k for k, v in libelle_composant.items()}

    colonne_panier, colonne_portee = st.columns([2, 1])
    panier_sku = colonne_panier.selectbox(
        "Panier", paniers["sku"].tolist(), format_func=dict(zip(paniers["sku"], paniers["produit"])).get
    )
    portees = ["Composition par défaut", f"Uniquement le jeudi {cycle['date_livraison']:%d/%m/%Y}"]
    portee = colonne_portee.radio("S'applique à", portees)
    cycle_cible = None if portee == portees[0] else int(cycle_id)

    # Composition affichée : celle du cycle si elle existe, sinon celle par défaut comme point de départ.
    du_panier = compositions[compositions["panier_sku"] == panier_sku]
    propre = du_panier[du_panier["cycle_id"] == cycle_cible] if cycle_cible else du_panier[du_panier["cycle_id"].isna()]
    if cycle_cible and propre.empty:
        st.caption("Pas encore de composition propre à ce cycle : la composition par défaut sert de base.")
        propre = du_panier[du_panier["cycle_id"].isna()]

    tableau = pd.DataFrame({
        "produit": propre["composant_sku"].map(libelle_composant).tolist(),
        "quantite": pd.to_numeric(propre["quantite"]).astype(float).tolist(),
    })
    edite = st.data_editor(
        tableau,
        num_rows="dynamic",
        width="stretch",
        key=f"composition-{panier_sku}-{cycle_cible}",
        column_config={
            "produit": st.column_config.SelectboxColumn(
                "Produit · unité", options=sorted(libelle_composant.values()), required=True
            ),
            "quantite": st.column_config.NumberColumn("Quantité par panier", min_value=0.01, step=0.05, required=True),
        },
    )

    # Enregistrement après vérification (pas de doublon, quantités > 0…).
    gauche, droite, _ = st.columns([1, 1, 3])
    if gauche.button("Enregistrer la composition", type="primary"):
        lignes_saisies = edite.dropna(how="all")
        choix = [(sku_composant.get(r.produit), float(r.quantite or 0)) for r in lignes_saisies.itertuples()]
        try:
            valider_composition(choix, panier_sku)
            database.enregistrer_composition(logistique, panier_sku, cycle_cible, choix)
            st.toast("Composition enregistrée", icon="✅")
            st.rerun()
        except ValueError as erreur:
            st.error(str(erreur))
    if cycle_cible and not du_panier[du_panier["cycle_id"] == cycle_cible].empty:
        if droite.button("Revenir à la composition par défaut"):
            database.enregistrer_composition(logistique, panier_sku, cycle_cible, [])
            st.rerun()
