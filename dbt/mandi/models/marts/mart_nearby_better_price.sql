-- For every (date, market, commodity), the best market within nearby_radius_km after
-- subtracting an ASSUMED transport cost (var transport_cost_per_qtl_km, Rs/quintal/km).
-- Only identical commodity + variety + grade are compared (apples to apples).
{% set radius = var('nearby_radius_km') %}
{% set cost = var('transport_cost_per_qtl_km') %}

with priced as (
    select
        f.arrival_date,
        f.commodity_sk,
        f.market_id_canonical,
        f.modal_price,
        m.market_name_canonical,
        m.district_name,
        m.state_name,
        m.lat,
        m.lon
    from {{ ref('fct_mandi_price_daily') }} as f
    inner join {{ ref('dim_market') }} as m
        on f.market_id_canonical = m.market_id_canonical and m.is_current
    where m.lat is not null and m.lon is not null
        and not f.is_price_anomaly  -- flagged typos would fake huge gains
),

pairs as (
    select
        a.arrival_date,
        a.commodity_sk,
        a.market_id_canonical,
        a.market_name_canonical,
        a.district_name,
        a.state_name,
        a.modal_price                                       as own_modal,
        b.market_id_canonical                               as nearby_market_id,
        b.market_name_canonical                             as best_nearby_market,
        b.district_name                                     as nearby_district,
        b.modal_price                                       as nearby_modal,
        {{ haversine_km('a.lat', 'a.lon', 'b.lat', 'b.lon') }} as distance_km
    from priced as a
    inner join priced as b
        on a.arrival_date = b.arrival_date
        and a.commodity_sk = b.commodity_sk
        and a.market_id_canonical <> b.market_id_canonical
        -- cheap bounding box before the exact distance (1 deg lat ~ 111 km)
        and abs(a.lat - b.lat) <= {{ radius }} / 111.0
        and abs(a.lon - b.lon) <= {{ radius }} / (111.0 * cos(radians(a.lat)))
),

scored as (
    select
        *,
        round(distance_km * {{ cost }}, 2)                       as est_transport_cost,
        round(nearby_modal - own_modal - distance_km * {{ cost }}, 2) as net_gain,
        count(*) over (partition by arrival_date, commodity_sk, market_id_canonical)
            as n_markets_in_radius
    from pairs
    where distance_km <= {{ radius }}
)

select
    s.arrival_date                    as date,
    s.market_id_canonical,
    s.market_name_canonical           as market,
    s.district_name,
    s.state_name,
    c.commodity_canonical             as commodity,
    c.variety,
    c.grade,
    s.own_modal,
    s.best_nearby_market,
    s.nearby_market_id,
    s.nearby_district,
    s.best_nearby_modal,
    round(s.distance_km, 1)           as distance_km,
    s.est_transport_cost,
    s.net_gain,
    s.net_gain > 0                    as has_better_nearby,
    s.n_markets_in_radius,
    {{ radius }}                      as radius_km,
    {{ cost }}                        as transport_cost_per_qtl_km
from (select *, nearby_modal as best_nearby_modal from scored) as s
inner join {{ ref('dim_commodity') }} as c
    on s.commodity_sk = c.commodity_sk
qualify row_number() over (
    partition by s.arrival_date, s.commodity_sk, s.market_id_canonical
    order by s.net_gain desc, s.distance_km asc
) = 1
