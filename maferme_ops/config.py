"""Paramètres de connexion aux deux bases, lus dans le fichier .env."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

# Dossier racine du projet (là où se trouve le fichier .env).
RACINE = Path(__file__).resolve().parents[1]


class ErreurConfiguration(ValueError):
    """Levée quand le .env est incomplet ou invalide."""


@dataclass(frozen=True)
class Base:
    """Paramètres d'une base MySQL."""

    host: str
    port: int
    nom: str
    utilisateur: str
    mot_de_passe: str = field(repr=False)  # jamais affiché dans les logs
    lecture_seule: bool


@dataclass(frozen=True)
class Configuration:
    """Les deux bases utilisées par l'application."""

    boutique: Base  # WooCommerce, en lecture seule
    logistique: Base  # maferme_ops, en lecture et écriture


def _base(prefixe: str, lecture_seule: bool) -> Base:
    """Lit les variables PREFIXE_DB_* du .env et vérifie qu'elles sont toutes présentes."""
    valeurs = {cle: os.environ.get(f"{prefixe}_DB_{cle}", "").strip() for cle in ("HOST", "PORT", "NAME", "USER")}
    manquantes = [f"{prefixe}_DB_{cle}" for cle, v in valeurs.items() if not v]
    if not os.environ.get(f"{prefixe}_DB_PASSWORD"):
        manquantes.append(f"{prefixe}_DB_PASSWORD")
    if manquantes:
        raise ErreurConfiguration("Variables manquantes dans .env : " + ", ".join(manquantes))
    if not valeurs["PORT"].isdigit():
        raise ErreurConfiguration(f"{prefixe}_DB_PORT doit être un nombre.")
    return Base(
        host=valeurs["HOST"],
        port=int(valeurs["PORT"]),
        nom=valeurs["NAME"],
        utilisateur=valeurs["USER"],
        mot_de_passe=os.environ[f"{prefixe}_DB_PASSWORD"],
        lecture_seule=lecture_seule,
    )


def charger_configuration(fichier_env: Path = RACINE / ".env") -> Configuration:
    """Charge le .env puis renvoie la configuration des deux bases."""
    load_dotenv(fichier_env)
    return Configuration(
        boutique=_base("BOUTIQUE", lecture_seule=True),
        logistique=_base("LOGISTIQUE", lecture_seule=False),
    )
