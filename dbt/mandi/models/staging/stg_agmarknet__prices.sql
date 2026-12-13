-- Typed, trimmed, standardised API records. One row per raw record (no dedupe here).
with source as (
    select * from {{ source('raw', 'agmarknet_prices') }}
)

select
    {{ clean_text('state') }}                         as state,
    {{ clean_text('district') }}                      as district,
    {{ clean_text('market') }}                        as market,
    {{ clean_text('commodity') }}                     as commodity,
    coalesce({{ clean_text('variety') }}, 'Other')   as variety,
    coalesce({{ clean_text('grade') }}, 'FAQ')        as grade,

    {{ text_key('state') }}                           as state_key,
    {{ text_key('district') }}                        as district_key,
    {{ text_key('market') }}                          as market_key,
    {{ text_key('commodity') }}                       as commodity_key,

    arrival_date                                      as arrival_date_raw,
    {{ parse_agmark_date('arrival_date') }}           as arrival_date,
    {{ parse_price('min_price') }}                    as min_price,
    {{ parse_price('max_price') }}                    as max_price,
    {{ parse_price('modal_price') }}                  as modal_price,

    _record_hash,
    _ingest_date                                      as ingest_date,
    _source                                           as source,
    _source_file                                      as source_file,
    _loaded_at                                        as loaded_at
from source
