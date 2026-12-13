-- Canonical market attributes (input to the SCD2 snapshot that feeds dim_market).
with seen as (
    select
        canonical_market_id,
        arg_max(canonical_market_name, ingest_date) as market_name_canonical,
        arg_max(district, ingest_date)              as district_name,
        arg_max(state, ingest_date)                 as state_name,
        bool_or(is_market_resolved)                 as is_market_resolved,
        min(ingest_date)                            as first_seen_ingest_date,
        max(ingest_date)                            as last_seen_ingest_date,
        count(distinct market_key)                  as n_raw_spellings
    from {{ ref('int_prices__resolved') }}
    group by canonical_market_id
)

select
    s.*,
    g.lat,
    g.lon,
    coalesce(g.geocode_confidence, 'not_geocoded') as geocode_confidence
from seen as s
left join {{ ref('stg_market_geocodes') }} as g
    on s.canonical_market_id = g.canonical_market_id
