USE maferme_ops;

INSERT INTO cycles (date_livraison, cloture, statut) VALUES
  ('2026-11-05', '2026-11-04 12:00:00', 'livre'),
  ('2026-11-12', '2026-11-11 12:00:00', 'livre'),
  ('2026-11-19', '2026-11-18 12:00:00', 'livre'),
  ('2026-11-26', '2026-11-25 12:00:00', 'livre'),
  ('2026-12-03', '2026-12-02 12:00:00', 'ouvert');

CREATE TEMPORARY TABLE tmp_membres AS
SELECT id, ROW_NUMBER() OVER (ORDER BY id) - 1 AS rang FROM membres_equipe;

CREATE TEMPORARY TABLE tmp_commandes AS
SELECT
  o.id AS commande_id,
  o.status AS statut_woo,
  CAST(m.meta_value AS UNSIGNED) AS etablissement_id,
  (SELECT c.id FROM cycles c
    WHERE c.cloture > CONVERT_TZ(o.date_created_gmt, '+00:00', '+01:00')
    ORDER BY c.cloture LIMIT 1) AS cycle_id
FROM tdnetwhmfd.wp_wc_orders o
JOIN tdnetwhmfd.wp_wc_orders_meta m ON m.order_id = o.id AND m.meta_key = '_mfd_etablissement_id'
WHERE o.type = 'shop_order';

INSERT INTO livraisons (cycle_id, etablissement_id, equipe_id, statut, livree_le, receptionnee_le, receptionnee_par)
SELECT
  c.id,
  e.etablissement_id,
  (SELECT id FROM equipes WHERE nom = 'Équipe Ma Ferme'),
  IF(c.statut = 'livre', 'receptionnee', 'prevue'),
  IF(c.statut = 'livre', TIMESTAMP(c.date_livraison, '11:30:00'), NULL),
  IF(c.statut = 'livre', TIMESTAMP(c.date_livraison, '11:45:00'), NULL),
  IF(c.statut = 'livre', (SELECT id FROM tmp_membres WHERE rang = MOD(c.id + e.etablissement_id, 6)), NULL)
FROM cycles c
CROSS JOIN (SELECT DISTINCT etablissement_id FROM tmp_commandes) e
ORDER BY c.date_livraison, e.etablissement_id;

INSERT INTO remises (livraison_id, commande_id, statut, remise_le, remise_par, commentaire)
SELECT
  l.id,
  t.commande_id,
  CASE
    WHEN c.statut <> 'livre' THEN 'a_remettre'
    WHEN MOD(t.commande_id, 11) = 0 THEN 'non_recuperee'
    ELSE 'remise'
  END,
  CASE
    WHEN c.statut <> 'livre' THEN NULL
    WHEN MOD(t.commande_id, 11) = 0 THEN TIMESTAMP(c.date_livraison, '14:00:00')
    ELSE TIMESTAMP(c.date_livraison, '12:00:00') + INTERVAL MOD(t.commande_id * 7, 120) MINUTE
  END,
  IF(c.statut = 'livre', (SELECT id FROM tmp_membres WHERE rang = MOD(t.commande_id, 6)), NULL),
  IF(c.statut = 'livre' AND MOD(t.commande_id, 11) = 0, 'Salarié absent au créneau de retrait', NULL)
FROM tmp_commandes t
JOIN cycles c ON c.id = t.cycle_id
JOIN livraisons l ON l.cycle_id = t.cycle_id AND l.etablissement_id = t.etablissement_id
WHERE t.statut_woo NOT IN ('wc-refunded', 'wc-cancelled', 'wc-failed');

UPDATE livraisons SET responsable_id = receptionnee_par WHERE statut = 'receptionnee';

DROP TEMPORARY TABLE tmp_commandes;
DROP TEMPORARY TABLE tmp_membres;
