#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

wp() { docker compose run --rm -T cli wp "$@" 2> >(grep -v ' Container ' >&2); }

entreprise() {
  local nom="$1" domaines="$2" id
  id=$(wp post create --post_type=mfd_entreprise --post_status=publish --post_title="$nom" --porcelain)
  wp post meta update "$id" _mfd_domaines "$domaines" >/dev/null
  echo "$id"
}

etablissement() {
  local entreprise_id="$1" nom="$2" adresse="$3" code_postal="$4" ville="$5" id
  id=$(wp post create --post_type=mfd_etablissement --post_status=publish --post_parent="$entreprise_id" \
        --post_title="$nom" --porcelain)
  wp post meta update "$id" _mfd_adresse "$adresse" >/dev/null
  wp post meta update "$id" _mfd_code_postal "$code_postal" >/dev/null
  wp post meta update "$id" _mfd_ville "$ville" >/dev/null
  wp post meta update "$id" _mfd_jour "jeudi" >/dev/null
  echo "$id"
}

kpmg=$(entreprise "KPMG" "kpmg.fr")
etablissement "$kpmg" "KPMG Lyon" "51 rue de Saint-Cyr" "69009" "Lyon"

exceliances=$(entreprise "Exceliances" "exceliances.fr")
etablissement "$exceliances" "Exceliances Lyon" "70 avenue Tony Garnier" "69007" "Lyon"
