-- Share of trades below the Minimum Support Price, by state x commodity x month.
-- CAVEAT: MSP applies to Fair Average Quality (FAQ) produce, while mandi records cover all
-- qualities. This is an indicator of price stress, not proof of MSP violation.
with trades as (
    select
        f.arrival_date,
        f.modal_price,
        m.state_name,
        c.commodity_canonical,
        c.msp_crop_key
    from {{ ref('fct_mandi_price_daily') }} as f
    inner join {{ ref('dim_commodity') }} as c on f.commodity_sk = c.commodity_sk
    inner join {{ ref('dim_market') }} as m
        on f.market_id_canonical = m.market_id_canonical and m.is_current
    where c.is_msp_crop
        and not f.is_price_anomaly
),

with_msp as (
    select
        t.*,
        msp.msp_per_quintal,
        msp.marketing_season
    from trades as t
    inner join {{ ref('msp') }} as msp
        on t.msp_crop_key = msp.msp_crop_key
        and t.arrival_date between msp.valid_from and msp.valid_to
)

select
    state_name                                   as state,
    commodity_canonical                          as commodity,
    date_trunc('month', arrival_date)::date      as month,
    any_value(marketing_season)                  as marketing_season,
    any_value(msp_per_quintal)                   as msp_per_quintal,
    count(*)                                     as n_trades,
    count(*) filter (where modal_price < msp_per_quintal) as n_below_msp,
    round(100.0 * count(*) filter (where modal_price < msp_per_quintal) / count(*), 1)
        as pct_below_msp,
    round(avg(msp_per_quintal - modal_price) filter (where modal_price < msp_per_quintal), 1)
        as avg_gap_to_msp,
    round(median(modal_price), 1)                as median_modal_price
from with_msp
group by all
