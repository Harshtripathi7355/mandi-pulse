-- Attach canonical market (entity resolution) and canonical commodity to every record.
with prices as (
    select * from {{ ref('stg_agmarknet__prices') }}
),

aliases as (
    select * from {{ ref('stg_market_aliases') }}
),

commodities as (
    select * from {{ ref('commodity_map') }}
)

select
    p.*,
    coalesce(a.canonical_market_id, {{ market_id('p.state', 'p.district', 'p.market') }})
        as canonical_market_id,
    coalesce(a.canonical_market_name, p.market)        as canonical_market_name,
    a.canonical_market_id is not null                  as is_market_resolved,
    coalesce(c.commodity_canonical, p.commodity)       as commodity_canonical,
    coalesce(c.commodity_group, 'Other')               as commodity_group,
    c.msp_crop_key,
    coalesce(c.is_msp_crop, false)                     as is_msp_crop
from prices as p
left join aliases as a
    on p.state_key = a.state_key
    and p.district_key = a.district_key
    and p.market_key = a.market_key
left join commodities as c
    on p.commodity_key = c.commodity_key
