CREATE OR REPLACE VIEW system.new_auction_assignment_queue AS
WITH auction_rows AS (
    SELECT
        auction_record.marketplace,
        auction_record.listing_id,
        to_jsonb(
            auction_record
        ) AS auction_payload
    FROM warehouse.auction AS auction_record
)
SELECT
    auction_rows.marketplace,
    auction_rows.listing_id,
    COALESCE(
        NULLIF(
            auction_rows.auction_payload
                ->> 'title',
            ''
        ),
        NULLIF(
            auction_rows.auction_payload
                ->> 'auction_title',
            ''
        ),
        NULLIF(
            auction_rows.auction_payload
                ->> 'listing_title',
            ''
        ),
        NULLIF(
            auction_rows.auction_payload
                ->> 'item_title',
            ''
        ),
        'Untitled auction'
    ) AS display_title,
    COALESCE(
        NULLIF(
            auction_rows.auction_payload
                ->> 'catalog_number',
            ''
        ),
        NULLIF(
            auction_rows.auction_payload
                ->> 'catalog',
            ''
        ),
        NULLIF(
            auction_rows.auction_payload
                ->> 'catalog_hint',
            ''
        )
    ) AS catalog_hint,
    COALESCE(
        NULLIF(
            auction_rows.auction_payload
                ->> 'url',
            ''
        ),
        NULLIF(
            auction_rows.auction_payload
                ->> 'auction_url',
            ''
        ),
        NULLIF(
            auction_rows.auction_payload
                ->> 'listing_url',
            ''
        ),
        NULLIF(
            auction_rows.auction_payload
                ->> 'source_url',
            ''
        )
    ) AS source_url,
    COALESCE(
        NULLIF(
            auction_rows.auction_payload
                ->> 'updated_at',
            ''
        ),
        NULLIF(
            auction_rows.auction_payload
                ->> 'ingested_at',
            ''
        ),
        NULLIF(
            auction_rows.auction_payload
                ->> 'fetched_at',
            ''
        ),
        NULLIF(
            auction_rows.auction_payload
                ->> 'created_at',
            ''
        )
    ) AS source_changed_at,
    'UNASSIGNED'::text AS queue_status,
    md5(
        auction_rows.marketplace
        || '|'
        || auction_rows.listing_id
    ) AS identity_fingerprint,
    auction_rows.auction_payload
FROM auction_rows
WHERE NOT EXISTS (
    SELECT 1
    FROM warehouse.auction_pressing_assignment
        AS assignment
    WHERE assignment.marketplace =
            auction_rows.marketplace
      AND assignment.listing_id =
            auction_rows.listing_id
);
