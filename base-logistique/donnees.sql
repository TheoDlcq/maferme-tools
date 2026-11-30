USE maferme_ops;

INSERT INTO equipes (etablissement_id, nom) VALUES (NULL, 'Équipe Ma Ferme');

INSERT INTO membres_equipe (equipe_id, nom)
SELECT id, m.nom
FROM equipes
JOIN (
  SELECT 'Florian Brusacoram' AS nom UNION ALL
  SELECT 'Lucas' UNION ALL
  SELECT 'Iseline Suquet' UNION ALL
  SELECT 'Louis Delanoue' UNION ALL
  SELECT 'Emma Lefevre' UNION ALL
  SELECT 'Pierre Mignon'
) AS m
WHERE equipes.nom = 'Équipe Ma Ferme';
