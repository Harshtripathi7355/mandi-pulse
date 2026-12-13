{{
    config(
        materialized='incremental',
        unique_key='price_key',
        incremental_strategy='delete+insert',
        on_schema_change='append_new_columns'
    )
}}
-- Grain: arrival_date x canonical market x commodity x variety x grade.
-- Incremental with a lookback window: every run reprocesses the last `lookback_days` of
-- ingests, because Agmarknet keeps updating recent days (late-arriving rows/corrections).

with prices as (
    select * from {{ ref('int_prices__flagged') }}
    {% if is_incremental() %}
    where ingest_date >= (
        select coalesce(max(ingest_date), date '1900-01-01') from {{ this }}
    ) - interval {{ var('lookback_days') }} day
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
