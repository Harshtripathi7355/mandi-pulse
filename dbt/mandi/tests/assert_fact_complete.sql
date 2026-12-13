-- The incremental fact must hold exactly the rows that passed the hard rules and won the
-- dedupe, with current values. Catches partitions the incremental window skipped (e.g. a
-- historical backfill loaded after newer daily captures), stale anomaly flags, and rows whose
-- price_key no longer exists upstream.
with expected as (
    select
        price_key,
        arrival_date,
        canonical_market_id as market_id_canonical,
        modal_price,
        is_price_anomaly,
        ingest_date,
        source
    from {{ ref('int_prices__flagged') }}
),

actual as (
    select
        price_key,
        arrival_date,
        market_id_canonical,
        modal_price,
        is_price_anomaly,
        ingest_date,
        source
    from {{ ref('fct_mandi_price_daily') }}
),

missing as (
    select * from expected
    except
    select * from actual
),

unexpected as (
    select * from actual
    except
    select * from expected
)

select 'missing_from_fact' as problem, * from missing
union all
select 'not_upstream' as problem, * from unexpected
