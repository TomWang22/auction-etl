-- Project assignment-queue display fields from warehouse.auction columns.
-- The previous view built to_jsonb(auction_record) for every warehouse row,
-- then extracted title/catalog/url/created_at from that JSON and sorted the
-- JSON text. warehouse.auction already stores those columns.

CREATE OR REPLACE VIEW system.new_auction_assignment_queue AS
SELECT
    auction_record.marketplace,
    auction_record.listing_id,
    COALESCE(
        NULLIF(auction_record.title, ''),
        'Untitled auction'
    ) AS display_title,
    NULLIF(auction_record.catalog_number, '')::text AS catalog_hint,
    NULLIF(auction_record.auction_url, '') AS source_url,
    NULLIF(to_jsonb(auction_record.created_at) #>> '{}', '') AS source_changed_at,
    'UNASSIGNED'::text AS queue_status,
    md5(
        auction_record.marketplace
        || '|'
        || auction_record.listing_id
    ) AS identity_fingerprint,
    to_jsonb(auction_record) AS auction_payload
FROM warehouse.auction AS auction_record
WHERE NOT EXISTS (
    SELECT 1
    FROM warehouse.auction_pressing_assignment AS assignment
    WHERE assignment.marketplace = auction_record.marketplace
      AND assignment.listing_id = auction_record.listing_id
);
