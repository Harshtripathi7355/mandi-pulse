{{
    config(
        materialized='incremental',
        unique_key='price_key',
        incremental_strategy='delete+insert',
        on_schema_change='append_new_columns',
        post_hook=[
            "delete from {{ this }} where price_key not in
             (select price_key from {{ ref('int_prices__deduped') }})"
        ]
    )
}}
-- Grain: arrival_date x canonical market x commodity x variety x grade.
-- Incremental with a lookback window: every run reprocesses the last `lookback_days` of
-- ingests, because Agmarknet keeps updating recent days (late-arriving rows/corrections).
-- Rows that are new or differ from the fact although they are older than the window (a
-- historical backfill loaded after newer daily captures, a changed entity-resolution or
-- state mapping) are reprocessed too, with the 31 days after them whose trailing 30-day
-- median, and so the anomaly flag, they can change. The post-hook removes rows whose
-- price_key no longer exists upstream (e.g. after an entity-resolution split).

with flagged as (
    select * from {{ ref('int_prices__flagged') }}
),

{% if is_incremental() %}
changed as (
    select
        price_key, arrival_date, canonical_market_id, modal_price, is_price_anomaly,
        ingest_date, source
    from flagged
    except
    select
        price_key, arrival_date, market_id_canonical, modal_price, is_price_anomaly,
        ingest_date, source
    from {{ this }}
),

reprocess as (
    select
        min(arrival_date)                       as from_date,
        max(arrival_date) + interval 31 day     as to_date
    from changed
),
{% endif %}

prices as (
    select flagged.* from flagged
    {% if is_incremental() %}
    cross join reprocess as r
    where flagged.ingest_date >= (
        select coalesce(max(ingest_date), date '1900-01-01') from {{ this }}
    ) - interval {{ var('lookback_days') }} day
        or flagged.arrival_date between r.from_date and r.to_date
    {% endif %}
),

markets as (
    select * from {{ ref('dim_market') }}
where is_current
)

select
    p.price_key,
    cast(strftime(p.arrival_date, '%Y%m%d') as integer) as date_key,
    p.arrival_date,
    m.market_sk,
    p.canonical_market_id                               as market_id_canonical,
    md5(concat_ws('|', p.commodity_canonical, upper(p.variety), upper(p.grade))) as commodity_sk,
    p.min_price,
    p.max_price,
    p.modal_price,
    p.max_price - p.min_price                           as price_spread,
    p.is_price_anomaly,
    p.dq_flags,
    p.trailing_30d_median,
    p.n_source_rows,
    p.ingest_date,
    p.source,
    p.source_file
from prices as p
left join markets as m
    on p.canonical_market_id = m.market_id_canonical
