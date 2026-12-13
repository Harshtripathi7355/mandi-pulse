-- How integrated are markets? Coefficient of variation of the modal price across markets of
-- the same commodity (+variety+grade) in a state on a day. High CV = weak market integration.
select
    c.commodity_canonical                       as commodity,
    c.variety,
    c.grade,
    m.state_name                                as state,
    f.arrival_date                              as date,
    count(distinct f.market_id_canonical)       as n_markets,
    round(avg(f.modal_price), 1)                as mean_modal_price,
    round(stddev_samp(f.modal_price), 1)        as std_modal_price,
    round(stddev_samp(f.modal_price) / nullif(avg(f.modal_price), 0), 4) as cv_of_modal_price,
    min(f.modal_price)                          as min_modal_price,
    max(f.modal_price)                          as max_modal_price
from {{ ref('fct_mandi_price_daily') }} as f
inner join {{ ref('dim_commodity') }} as c on f.commodity_sk = c.commodity_sk
inner join {{ ref('dim_market') }} as m
    on f.market_id_canonical = m.market_id_canonical and m.is_current
where not f.is_price_anomaly
group by all
having count(distinct f.market_id_canonical) >= {{ var('dispersion_min_markets') }}
