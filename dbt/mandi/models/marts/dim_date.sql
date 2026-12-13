with bounds as (
    select
        coalesce(min(arrival_date), current_date) - interval 1 day as start_date,
        greatest(coalesce(max(arrival_date), current_date), current_date) as end_date
    from {{ ref('int_prices__deduped') }}
),

spine as (
    select unnest(generate_series(start_date::date, end_date::date, interval 1 day))::date as date
    from bounds
)

select
    (strftime(s.date, '%Y%m%d'))::integer as date_key,
    s.date,
    dayname(s.date)                             as day_of_week,
    isodow(s.date) in (6, 7)                    as is_weekend,
    month(s.date)                               as month,
    monthname(s.date)                           as month_name,
    year(s.date)                                as year,
    cs.crop_season
from spine as s
left join {{ ref('crop_seasons') }} as cs
    on month(s.date) = cs.month
