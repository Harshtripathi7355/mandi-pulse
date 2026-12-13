-- SCD Type 2 market dimension (from snapshot snap_markets).
select
    dbt_scd_id                                   as market_sk,
    canonical_market_id                          as market_id_canonical,
    market_name_canonical,
    district_name,
    state_name,
    lat,
    lon,
    geocode_confidence,
    is_market_resolved,
    n_raw_spellings,
    first_seen_ingest_date,
    dbt_valid_from                               as valid_from,
    coalesce(dbt_valid_to, timestamp '9999-12-31') as valid_to,
    dbt_valid_to is null                         as is_current
from {{ ref('snap_markets') }}
