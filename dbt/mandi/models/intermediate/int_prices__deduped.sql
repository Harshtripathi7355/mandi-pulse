-- One row per grain: arrival_date x canonical market x commodity x variety x grade.
-- Only rows that pass the hard rules compete; the latest capture wins (later snapshots
-- carry corrections), so a bad re-capture never replaces an earlier good row.
with valid as (
    select
        *,
        md5(concat_ws('|',
            arrival_date, canonical_market_id, commodity_canonical, upper(variety), upper(grade)
        )) as price_key
    from {{ ref('int_prices__validated') }}
    where failed_rule is null
)

select
    * exclude (failed_rule),
    count(*) over (partition by price_key) as n_source_rows
from valid
qualify row_number() over (
    partition by price_key
    order by ingest_date desc, loaded_at desc, _record_hash asc
) = 1
