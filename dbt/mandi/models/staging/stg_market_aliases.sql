select
    {{ text_key('state') }}     as state_key,
    {{ text_key('district') }}  as district_key,
    {{ text_key('market') }}    as market_key,
    canonical_market_id,
    canonical_market_name,
    method                      as er_method,
    score                       as er_score
from {{ source('raw', 'market_aliases') }}
qualify row_number() over (
    partition by state_key, district_key, market_key order by score desc nulls last
) = 1
