# MaFerme Ops

Tableau de bord Streamlit pour préparer les livraisons hebdomadaires de Ma Ferme :
lecture des commandes de la boutique WooCommerce, suivi des livraisons par
établissement, remise des commandes sur site, bons de commande producteurs et
compositions des paniers.

## Architecture

L'application s'appuie sur deux bases MySQL :

| Base | Rôle | Accès |
|------|------|-------|
| **Boutique** (WooCommerce) | catalogue, commandes, établissements | lecture seule |
| **Logistique** (`maferme_ops`) | cycles, livraisons, équipes, remises, compositions | lecture / écriture |

```
app.py                 Dashboard Streamlit (4 onglets)
maferme_ops/
  config.py            Lecture du .env
  database.py          Requêtes SQL sur les deux bases
  services.py          Logique métier (fenêtres de cycle, agrégations…)
  exports.py           Exports Excel (bons de commande, listes de remise)
base-logistique/       Schéma et données de la base logistique
boutique-locale/       WordPress + WooCommerce local (Docker) avec données de démo
static/                Logo et polices (Space Grotesk, Space Mono — licence OFL)
tests/                 Tests pytest
docs/                  Modèle de données cible
```

## Installation

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt
```

### Configuration

Créer un fichier `.env` à la racine :

```ini
BOUTIQUE_DB_HOST=127.0.0.1
BOUTIQUE_DB_PORT=3308
BOUTIQUE_DB_NAME=
BOUTIQUE_DB_USER=
BOUTIQUE_DB_PASSWORD=

LOGISTIQUE_DB_HOST=127.0.0.1
LOGISTIQUE_DB_PORT=
LOGISTIQUE_DB_NAME=maferme_ops
LOGISTIQUE_DB_USER=
LOGISTIQUE_DB_PASSWORD=
```

Le fichier `.env` n'est jamais versionné.

### Boutique locale (développement)

Une boutique WooCommerce de test tourne avec Docker. Créer
`boutique-locale/.env` avec `MYSQL_ROOT_PASSWORD` et `WP_DB_PASSWORD`, puis :

```bash
cd boutique-locale
docker compose up -d          # MySQL sur 127.0.0.1:3308, WordPress sur http://127.0.0.1:8088
./etablissements.sh           # crée les entreprises et établissements
```

Les scripts `import_catalogue.php` et `import_commandes.php` importent les
données de `boutique-locale/donnees/` via le service `cli` (WP-CLI).

### Base logistique

```bash
mysql < base-logistique/schema.sql
mysql < base-logistique/donnees.sql
mysql < base-logistique/donnees_demo.sql       # optionnel : données de démo
mysql < base-logistique/compositions_demo.sql  # optionnel : paniers de démo
```

## Lancement

```bash
.venv/bin/streamlit run app.py
```

## Tests

```bash
.venv/bin/pytest
```

`tests/test_bases.py` nécessite que la boutique locale et la base logistique
soient accessibles.
