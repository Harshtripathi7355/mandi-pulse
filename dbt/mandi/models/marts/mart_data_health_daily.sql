-- One row per captured snapshot: volume, quarantine, freshness, new markets, test results.
with manifests as (
    select
        _ingest_date as ingest_date,
        _source      as source,
        status       as capture_status,
        rows         as rows_ingested,
        total_reported,
        pages
    from {{ source('raw', 'ingest_manifests') }}
),

staged as (
    select
        ingest_date,
        source,
        max(arrival_date)                       as max_arrival_date,
        count(distinct arrival_date)            as n_arrival_dates
    from {{ ref('stg_agmarknet__prices') }}
    group by all
),

quarantined as (
    select ingest_date, source, count(*) as rows_quarantined
    from {{ ref('quarantine_prices') }}
    group by all
),

new_markets as (
    select first_seen_ingest_date as ingest_date, count(*) as n_new_markets_seen
    from {{ ref('int_markets') }}
    group by all
),

unresolved as (
    select ingest_date, count(distinct market_key) as n_unresolved_market_names
    from {{ ref('int_prices__resolved') }}
    where not is_market_resolved
    group by all
),

latest_runs as (
    select *
    from {{ source('raw', 'dbt_test_results') }}
    -- keep only the latest dbt run of each day
    qualify run_started_at = max(run_started_at) over (partition by run_date)
),

tests as (
    select
        run_date                                            as ingest_date,
        count(*) filter (where status = 'pass')             as tests_passed,
        count(*) filter (where status in ('fail', 'error')) as tests_failed,
        count(*) filter (where status = 'warn')             as tests_warned
    from latest_runs
    group by all
)

select
    m.ingest_date,
    m.source,
    m.capture_status,
    m.rows_ingested,
    m.total_reported,
    m.pages,
    coalesce(q.rows_quarantined, 0)                     as rows_quarantined,
    round(100.0 * coalesce(q.rows_quarantined, 0) / nullif(m.rows_ingested, 0), 2)
        as pct_quarantined,
    s.max_arrival_date,
    s.n_arrival_dates,
    datediff('day', s.max_arrival_date, m.ingest_date)  as freshness_lag_days,
    round(
        m.rows_ingested / nullif(avg(m.rows_ingested) over (
            partition by m.source order by m.ingest_date
            rows between 7 preceding and 1 preceding
        ), 0),
        3
    )                                                   as rows_vs_prev_7d_avg,
    coalesce(n.n_new_markets_seen, 0)                   as n_new_markets_seen,
    coalesce(u.n_unresolved_market_names, 0)            as n_unresolved_market_names,
    t.tests_passed,
    t.tests_failed,
    t.tests_warned
from manifests as m
left join staged as s using (ingest_date, source)
left join quarantined as q using (ingest_date, source)
left join new_markets as n using (ingest_date)
left join unresolved as u using (ingest_date)
left join tests as t using (ingest_date)
