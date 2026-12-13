-- Soft rule: modal price more than anomaly_ratio x above/below the trailing 30-day median of
-- the same commodity in the same state (excluding the day itself). Flag + warn, keep the row.
{% set ratio = var('anomaly_ratio') %}

with base as (
    select
        *,
        median(modal_price) over (
            partition by commodity_canonical, state_key
            order by arrival_date
            range between interval 30 days preceding and interval 1 day preceding
        ) as trailing_30d_median
    from {{ ref('int_prices__deduped') }}
)

select
    *,
    trailing_30d_median is not null
        and (
            modal_price > {{ ratio }} * trailing_30d_median
            or modal_price < trailing_30d_median / {{ ratio }}
        ) as is_price_anomaly,
    case
        when trailing_30d_median is not null
            and (
                modal_price > {{ ratio }} * trailing_30d_median
                or modal_price < trailing_30d_median / {{ ratio }}
            )
            then 'anomaly_vs_30d_median'
    end as dq_flags
from base
