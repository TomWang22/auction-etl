-- Idempotent post-restore ANALYZE for the local auction_warehouse.
-- Schema/indexes come from pg_restore + alembic; this refreshes planner stats.

DO $$
DECLARE
  rel text;
  targets text[] := ARRAY[
    'warehouse.auction',
    'warehouse.auction_detail',
    'warehouse.owned_copy',
    'warehouse.collection_bill',
    'ops.refresh_job',
    'ops.refresh_marketplace'
  ];
BEGIN
  FOREACH rel IN ARRAY targets
  LOOP
    BEGIN
      EXECUTE format('ANALYZE %s', rel);
    EXCEPTION
      WHEN undefined_table THEN
        RAISE NOTICE 'skip ANALYZE % (missing)', rel;
      WHEN invalid_schema_name THEN
        RAISE NOTICE 'skip ANALYZE % (missing schema)', rel;
    END;
  END LOOP;
END
$$;
