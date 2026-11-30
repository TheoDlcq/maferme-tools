<?php
defined( 'ABSPATH' ) || exit( "Usage : wp eval-file /boutique/import_catalogue.php\n" );

if ( false === strpos( home_url(), '127.0.0.1' ) ) {
	WP_CLI::error( 'Boutique locale uniquement.' );
}
if ( get_posts( [ 'post_type' => [ 'product', 'mfd_producteur' ], 'post_status' => 'any', 'numberposts' => 1 ] ) ) {
	WP_CLI::error( 'Des produits ou producteurs existent déjà : import annulé pour éviter les doublons.' );
}

function mfd_lire_csv( string $fichier ): array {
	$f      = fopen( "/boutique/donnees/$fichier", 'r' );
	$entete = fgetcsv( $f, 0, ';', '"', '' );
	$lignes = [];
	while ( ( $ligne = fgetcsv( $f, 0, ';', '"', '' ) ) !== false ) {
		if ( $ligne !== [ null ] ) {
			$lignes[] = array_combine( $entete, $ligne );
		}
	}
	fclose( $f );
	return $lignes;
}

$producteurs = [];
foreach ( mfd_lire_csv( 'producteurs.csv' ) as $p ) {
	$id = wp_insert_post( [ 'post_type' => 'mfd_producteur', 'post_status' => 'publish', 'post_title' => $p['nom'] ], true );
	if ( is_wp_error( $id ) ) {
		WP_CLI::error( $id );
	}
	foreach ( [ 'contact', 'email', 'telephone', 'ville' ] as $cle ) {
		update_post_meta( $id, "_mfd_$cle", $p[ $cle ] );
	}
	$producteurs[ $p['code'] ] = $id;
}
WP_CLI::log( count( $producteurs ) . ' producteurs' );

$attribut_id = wc_attribute_taxonomy_id_by_name( 'quantite' )
	?: wc_create_attribute( [ 'name' => 'Quantité', 'slug' => 'quantite', 'type' => 'select' ] );
register_taxonomy( 'pa_quantite', [ 'product' ], [] );

$formats = [];
foreach ( mfd_lire_csv( 'formats.csv' ) as $f ) {
	$formats[ $f['produit_sku'] ][] = $f;
}

$nb_produits = 0;
$nb_formats  = 0;
foreach ( mfd_lire_csv( 'produits.csv' ) as $p ) {
	$variable = isset( $formats[ $p['sku'] ] );
	$produit  = $variable ? new WC_Product_Variable() : new WC_Product_Simple();
	$produit->set_name( $p['nom'] );
	$produit->set_sku( $p['sku'] );
	$produit->set_status( 'publish' );

	$cat = term_exists( $p['categorie'], 'product_cat' ) ?: wp_insert_term( $p['categorie'], 'product_cat' );
	$produit->set_category_ids( [ (int) $cat['term_id'] ] );

	if ( '' !== $p['producteur'] ) {
		if ( ! isset( $producteurs[ $p['producteur'] ] ) ) {
			WP_CLI::error( "Producteur inconnu {$p['producteur']} pour {$p['sku']}" );
		}
		$produit->update_meta_data( '_mfd_producteur_id', $producteurs[ $p['producteur'] ] );
	}

	if ( $variable ) {
		$termes = [];
		foreach ( $formats[ $p['sku'] ] as $f ) {
			$t        = term_exists( $f['format'], 'pa_quantite' ) ?: wp_insert_term( $f['format'], 'pa_quantite' );
			$termes[] = (int) $t['term_id'];
		}
		$attribut = new WC_Product_Attribute();
		$attribut->set_id( $attribut_id );
		$attribut->set_name( 'pa_quantite' );
		$attribut->set_options( $termes );
		$attribut->set_visible( true );
		$attribut->set_variation( true );
		$produit->set_attributes( [ $attribut ] );
	} else {
		$produit->set_regular_price( $p['prix'] );
		$produit->update_meta_data( '_mfd_unite', $p['unite'] );
		$produit->update_meta_data( '_mfd_quantite', $p['quantite'] );
	}

	$produit_id = $produit->save();
	$nb_produits++;

	if ( $variable ) {
		foreach ( $formats[ $p['sku'] ] as $i => $f ) {
			$variation = new WC_Product_Variation();
			$variation->set_parent_id( $produit_id );
			$variation->set_attributes( [ 'pa_quantite' => get_term( $termes[ $i ], 'pa_quantite' )->slug ] );
			$variation->set_sku( $f['sku'] );
			$variation->set_regular_price( $f['prix'] );
			$variation->update_meta_data( '_mfd_unite', $f['unite'] );
			$variation->update_meta_data( '_mfd_quantite', $f['quantite'] );
			$variation->save();
			$nb_formats++;
		}
		WC_Product_Variable::sync( $produit_id );
	}
}

WP_CLI::success( "$nb_produits produits dont " . count( $formats ) . " à formats ($nb_formats formats)." );
