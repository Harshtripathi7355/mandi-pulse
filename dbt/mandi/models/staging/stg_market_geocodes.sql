select
    canonical_market_id,
    lat,
    lon,
    geocode_confidence
from {{ source('raw', 'market_geocodes') }}
where lat is not null and lon is not null
qualify row_number() over (partition by canonical_market_id order by geocode_confidence) = 1
