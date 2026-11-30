<?php
defined( 'ABSPATH' ) || exit( "Usage : wp eval-file /boutique/import_commandes.php\n" );

if ( false === strpos( home_url(), '127.0.0.1' ) ) {
	WP_CLI::error( 'Boutique locale uniquement.' );
}
if ( get_users( [ 'role' => 'customer', 'number' => 1 ] ) ) {
	WP_CLI::error( 'Des salariés existent déjà : import annulé pour éviter les doublons.' );
}

add_filter( 'pre_wp_mail', '__return_true' );
mt_srand( 2026 );

$paris      = new DateTimeZone( 'Europe/Paris' );
$maintenant = new DateTimeImmutable( 'now', $paris );

function mfd_meta( int $id, string $cle ): string {
	return (string) get_post_meta( $id, "_mfd_$cle", true );
}

function mfd_slug( string $texte ): string {
	return sanitize_title( remove_accents( $texte ) );
}

$etablissements = [];
foreach ( get_posts( [ 'post_type' => 'mfd_etablissement', 'post_status' => 'publish', 'numberposts' => -1 ] ) as $e ) {
	$entreprise = get_post( $e->post_parent );
	$domaines   = preg_split( '/[\s,;]+/', mfd_meta( $entreprise->ID, 'domaines' ), -1, PREG_SPLIT_NO_EMPTY );
	$etablissements[ $e->post_title ] = [
		'post'       => $e,
		'entreprise' => $entreprise,
		'domaine'    => $domaines[0],
		'adresse'    => trim( mfd_meta( $e->ID, 'adresse' ) . ', ' . mfd_meta( $e->ID, 'code_postal' ) . ' ' . mfd_meta( $e->ID, 'ville' ) ),
		'retrait'    => sprintf( 'Retrait chez %s — %s', $e->post_title, mfd_meta( $e->ID, 'jour' ) ),
	];
}

$salaries = [];
$f        = fopen( '/boutique/donnees/salaries.csv', 'r' );
$entete   = fgetcsv( $f, 0, ';', '"', '' );
while ( ( $ligne = fgetcsv( $f, 0, ';', '"', '' ) ) !== false ) {
	$s    = array_combine( $entete, $ligne );
	$etab = $etablissements[ $s['etablissement'] ] ?? WP_CLI::error( "Établissement inconnu : {$s['etablissement']}" );

	$email  = mfd_slug( $s['prenom'] ) . '.' . mfd_slug( $s['nom'] ) . '@' . $etab['domaine'];
	$client = new WC_Customer();
	$client->set_email( $email );
	$client->set_username( strstr( $email, '@', true ) );
	$client->set_password( wp_generate_password( 24 ) );
	$client->set_first_name( $s['prenom'] );
	$client->set_last_name( $s['nom'] );
	$client->set_display_name( $s['prenom'] . ' ' . $s['nom'] );
	$client->set_billing_first_name( $s['prenom'] );
	$client->set_billing_last_name( $s['nom'] );
	$client->set_billing_email( $email );
	$client->set_billing_company( $etab['entreprise']->post_title );
	$client->set_billing_city( mfd_meta( $etab['post']->ID, 'ville' ) );
	$client->set_billing_postcode( mfd_meta( $etab['post']->ID, 'code_postal' ) );
	$client->set_billing_country( 'FR' );
	$client->set_date_created( new WC_DateTime( '2026-10-15 09:00:00', $paris ) );
	$id = $client->save();

	update_user_meta( $id, '_mfd_entreprise_id', $etab['entreprise']->ID );
	update_user_meta( $id, '_mfd_etablissement_id', $etab['post']->ID );
	$salaries[] = [ 'client' => $client, 'etab' => $etab ];
}
WP_CLI::log( count( $salaries ) . ' salariés' );

$articles = [];
foreach ( wc_get_products( [ 'status' => 'publish', 'limit' => -1 ] ) as $produit ) {
	$poids = str_starts_with( $produit->get_sku(), 'PAN-' ) ? 5 : 1;
	$ids   = $produit->is_type( 'variable' ) ? $produit->get_children() : [ $produit->get_id() ];
	foreach ( $ids as $id ) {
		for ( $i = 0; $i < $poids; $i++ ) {
			$articles[] = $id;
		}
	}
}

$cycles = [];
for ( $semaine = 4; $semaine >= 0; $semaine-- ) {
	$jeudi    = new DateTimeImmutable( 'thursday this week 00:00', $paris );
	$jeudi    = $jeudi->modify( $jeudi < $maintenant->setTime( 0, 0 ) ? '+1 week' : '+0 day' )->modify( "-$semaine week" );
	$cloture  = $jeudi->modify( '-1 day' )->setTime( 12, 0 );
	$cycles[] = [ 'jeudi' => $jeudi, 'ouverture' => $cloture->modify( '-7 days' ), 'cloture' => $cloture ];
}

$statuts = [];
$total   = 0;
foreach ( $cycles as $cycle ) {
	$fin    = min( $cycle['cloture'], $maintenant );
	$passe  = $cycle['cloture'] <= $maintenant;
	foreach ( $salaries as $s ) {
		if ( mt_rand( 1, 100 ) > 65 ) {
			continue;
		}
		$debut = $cycle['ouverture']->getTimestamp();
		$date  = ( new DateTimeImmutable( '@' . mt_rand( $debut, $fin->getTimestamp() - 60 ) ) )->setTimezone( $paris );

		$commande = wc_create_order( [ 'customer_id' => $s['client']->get_id(), 'created_via' => 'checkout' ] );
		$choisis  = [];
		for ( $n = mt_rand( 1, 4 ); $n > 0; $n-- ) {
			$id = $articles[ mt_rand( 0, count( $articles ) - 1 ) ];
			if ( isset( $choisis[ $id ] ) ) {
				continue;
			}
			$choisis[ $id ] = true;
			$commande->add_product( wc_get_product( $id ), mt_rand( 1, 100 ) <= 80 ? 1 : 2 );
		}

		$retrait = new WC_Order_Item_Shipping();
		$retrait->set_method_title( $s['etab']['retrait'] );
		$retrait->set_method_id( 'mfd_retrait_entreprise' );
		$retrait->set_total( 0 );
		$commande->add_item( $retrait );

		$commande->update_meta_data( '_mfd_entreprise_id', $s['etab']['entreprise']->ID );
		$commande->update_meta_data( '_mfd_entreprise_nom', $s['etab']['entreprise']->post_title );
		$commande->update_meta_data( '_mfd_etablissement_id', $s['etab']['post']->ID );
		$commande->update_meta_data( '_mfd_etablissement_nom', $s['etab']['post']->post_title );
		$commande->update_meta_data( '_mfd_retrait', $s['etab']['retrait'] );
		$commande->update_meta_data( '_mfd_adresse', $s['etab']['adresse'] );

		foreach ( [ 'first_name', 'last_name', 'email', 'company', 'city', 'postcode', 'country' ] as $champ ) {
			$commande->{"set_billing_$champ"}( $s['client']->{"get_billing_$champ"}() );
		}
		$commande->set_currency( 'EUR' );
		$commande->set_payment_method( 'stripe' );
		$commande->set_payment_method_title( 'Carte bancaire' );
		$commande->set_date_created( $date->getTimestamp() );
		$commande->calculate_totals( false );

		$tirage = mt_rand( 1, 100 );
		if ( ! $passe && $tirage <= 5 ) {
			$commande->set_status( 'pending' );
		} else {
			$commande->set_date_paid( $date->getTimestamp() + 60 );
			$commande->set_transaction_id( 'pi_demo_' . wp_generate_password( 14, false ) );
			$commande->set_status( $passe ? 'completed' : 'processing' );
			if ( $passe ) {
				$commande->set_date_completed( $cycle['jeudi']->setTime( 12, 30 )->getTimestamp() );
			}
		}
		$commande->save();

		if ( $passe && $tirage > 97 ) {
			wc_create_refund( [
				'order_id'       => $commande->get_id(),
				'amount'         => $commande->get_total(),
				'reason'         => 'Annulation à la demande du client',
				'refund_payment' => false,
				'restock_items'  => false,
			] );
		}

		$statut              = wc_get_order( $commande->get_id() )->get_status();
		$statuts[ $statut ]  = ( $statuts[ $statut ] ?? 0 ) + 1;
		$total              += (float) $commande->get_total();
	}
	WP_CLI::log( 'Cycle du ' . $cycle['jeudi']->format( 'd/m/Y' ) . ' traité' );
}

WP_CLI::success( array_sum( $statuts ) . ' commandes, ' . number_format( $total, 2, ',', ' ' ) . ' € : ' . wp_json_encode( $statuts ) );
