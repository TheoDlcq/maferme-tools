CREATE DATABASE IF NOT EXISTS maferme_ops CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE maferme_ops;

CREATE TABLE cycles (
  id INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  date_livraison DATE NOT NULL UNIQUE,
  cloture DATETIME NOT NULL,
  statut ENUM('ouvert', 'clos', 'livre') NOT NULL DEFAULT 'ouvert'
) ENGINE=InnoDB;

CREATE TABLE compositions_paniers (
  id INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  panier_sku VARCHAR(100) NOT NULL,
  composant_sku VARCHAR(100) NOT NULL,
  cycle_id INT UNSIGNED NULL,
  quantite DECIMAL(10,3) NOT NULL,
  CONSTRAINT fk_composition_cycle FOREIGN KEY (cycle_id) REFERENCES cycles (id) ON DELETE CASCADE,
  CONSTRAINT ck_composition_quantite CHECK (quantite > 0),
  CONSTRAINT ck_composition_distincte CHECK (panier_sku <> composant_sku),
  UNIQUE KEY uq_composition (panier_sku, composant_sku, cycle_id)
) ENGINE=InnoDB;

CREATE TABLE equipes (
  id INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  etablissement_id BIGINT UNSIGNED NULL,
  nom VARCHAR(150) NOT NULL UNIQUE
) ENGINE=InnoDB;

CREATE TABLE membres_equipe (
  id INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  equipe_id INT UNSIGNED NOT NULL,
  user_id BIGINT UNSIGNED NULL,
  nom VARCHAR(150) NOT NULL,
  telephone VARCHAR(30) NULL,
  CONSTRAINT fk_membre_equipe FOREIGN KEY (equipe_id) REFERENCES equipes (id),
  UNIQUE KEY uq_membre (equipe_id, nom)
) ENGINE=InnoDB;

CREATE TABLE livraisons (
  id INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  cycle_id INT UNSIGNED NOT NULL,
  etablissement_id BIGINT UNSIGNED NOT NULL,
  equipe_id INT UNSIGNED NULL,
  statut ENUM('prevue', 'livree', 'receptionnee') NOT NULL DEFAULT 'prevue',
  livree_le DATETIME NULL,
  receptionnee_le DATETIME NULL,
  receptionnee_par INT UNSIGNED NULL,
  responsable_id INT UNSIGNED NULL,
  CONSTRAINT fk_livraison_cycle FOREIGN KEY (cycle_id) REFERENCES cycles (id),
  CONSTRAINT fk_livraison_equipe FOREIGN KEY (equipe_id) REFERENCES equipes (id),
  CONSTRAINT fk_livraison_receptionnaire FOREIGN KEY (receptionnee_par) REFERENCES membres_equipe (id),
  CONSTRAINT fk_livraison_responsable FOREIGN KEY (responsable_id) REFERENCES membres_equipe (id),
  UNIQUE KEY uq_livraison (cycle_id, etablissement_id)
) ENGINE=InnoDB;

CREATE TABLE remises (
  id INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  livraison_id INT UNSIGNED NOT NULL,
  commande_id BIGINT UNSIGNED NOT NULL UNIQUE,
  statut ENUM('a_remettre', 'remise', 'non_recuperee') NOT NULL DEFAULT 'a_remettre',
  remise_le DATETIME NULL,
  remise_par INT UNSIGNED NULL,
  commentaire VARCHAR(255) NULL,
  CONSTRAINT fk_remise_livraison FOREIGN KEY (livraison_id) REFERENCES livraisons (id) ON DELETE CASCADE,
  CONSTRAINT fk_remise_membre FOREIGN KEY (remise_par) REFERENCES membres_equipe (id)
) ENGINE=InnoDB;
