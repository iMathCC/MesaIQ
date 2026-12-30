# Planos de execução do relatório, com avaliações fictícias

30000 avaliações inventadas, em 11 meses. Nenhum plano foi guardado com avaliações reais. A leitura está no [resultado](REPORT.md).

## Momento A: Contagem por mês

```text
Sort  (cost=373.86..374.07 rows=83 width=24) (actual time=73304.491..73304.494 rows=11 loops=1)
  Sort Key: ((EXTRACT(year FROM timezone('UTC'::text, reviews.reviewed_at)))::integer) DESC, ((EXTRACT(month FROM timezone('UTC'::text, reviews.reviewed_at)))::integer) DESC
  Sort Method: quicksort  Memory: 25kB
  Buffers: shared hit=2837
  ->  HashAggregate  (cost=369.14..371.21 rows=83 width=24) (actual time=73304.455..73304.461 rows=11 loops=1)
        Group Key: (EXTRACT(year FROM timezone('UTC'::text, reviews.reviewed_at)))::integer, (EXTRACT(month FROM timezone('UTC'::text, reviews.reviewed_at)))::integer
        Batches: 1  Memory Usage: 24kB
        Buffers: shared hit=2834
        ->  Nested Loop Left Join  (cost=5.40..368.07 rows=107 width=24) (actual time=2.549..73280.738 rows=30000 loops=1)
              Join Filter: (review_analyses.review_id = reviews.id)
              Rows Removed by Join Filter: 449985000
              Buffers: shared hit=2834
              ->  Bitmap Heap Scan on reviews  (cost=5.12..356.55 rows=107 width=24) (actual time=2.500..19.139 rows=30000 loops=1)
                    Recheck Cond: (restaurant_id = 'd174aae5-3000-42d3-838f-32fabdac6786'::uuid)
                    Heap Blocks: exact=2132
                    Buffers: shared hit=2169
                    ->  Bitmap Index Scan on ix_reviews_restaurant_id_reviewed_at  (cost=0.00..5.09 rows=107 width=0) (actual time=2.035..2.035 rows=30000 loops=1)
                          Index Cond: (restaurant_id = 'd174aae5-3000-42d3-838f-32fabdac6786'::uuid)
                          Buffers: shared hit=37
              ->  Materialize  (cost=0.28..8.31 rows=1 width=32) (actual time=0.000..0.985 rows=15000 loops=30000)
                    Buffers: shared hit=665
                    ->  Index Scan using idx_review_analyses_lookup on review_analyses  (cost=0.28..8.31 rows=1 width=32) (actual time=0.029..8.536 rows=30000 loops=1)
                          Index Cond: (((provider_name)::text = 'inventado'::text) AND ((model_name)::text = 'inventado'::text) AND ((prompt_version)::text = 'v0'::text) AND ((status)::text = 'COMPLETED'::text))
                          Buffers: shared hit=665
Planning:
  Buffers: shared hit=251
Planning Time: 0.854 ms
Execution Time: 73305.198 ms
```

## Momento A: Críticas do mês

```text
Sort  (cost=150.01..150.01 rows=1 width=186) (actual time=10644.053..10644.057 rows=6 loops=1)
  Sort Key: (count(*)) DESC, (avg(anon_1.rating)), (CASE anon_1.category WHEN 'food_quality'::text THEN 0 WHEN 'delivery'::text THEN 1 WHEN 'packaging'::text THEN 2 WHEN 'customer_service'::text THEN 3 WHEN 'price_value'::text THEN 4 WHEN 'other'::text THEN 5 ELSE NULL::integer END)
  Sort Method: quicksort  Memory: 25kB
  Buffers: shared hit=866658
  ->  GroupAggregate  (cost=149.94..150.00 rows=1 width=186) (actual time=10643.712..10644.033 rows=6 loops=1)
        Group Key: anon_1.category
        Buffers: shared hit=866652
        ->  Sort  (cost=149.94..149.95 rows=1 width=80) (actual time=10643.635..10643.742 rows=1533 loops=1)
              Sort Key: anon_1.category
              Sort Method: quicksort  Memory: 108kB
              Buffers: shared hit=866652
              ->  Subquery Scan on anon_1  (cost=149.90..149.93 rows=1 width=80) (actual time=10641.987..10643.065 rows=1533 loops=1)
                    Buffers: shared hit=866649
                    ->  GroupAggregate  (cost=149.90..149.92 rows=1 width=128) (actual time=10641.986..10642.872 rows=1533 loops=1)
                          Group Key: reviews.id, review_aspects.category
                          Buffers: shared hit=866649
                          ->  Sort  (cost=149.90..149.91 rows=1 width=96) (actual time=10641.976..10642.085 rows=1533 loops=1)
                                Sort Key: reviews.id, review_aspects.category
                                Sort Method: quicksort  Memory: 132kB
                                Buffers: shared hit=866649
                                ->  Nested Loop  (cost=5.22..149.89 rows=1 width=96) (actual time=0.179..10639.899 rows=1533 loops=1)
                                      Buffers: shared hit=866646
                                      ->  Nested Loop  (cost=0.57..16.63 rows=1 width=34) (actual time=0.147..10613.712 rows=2571 loops=1)
                                            Join Filter: (reviews.id = review_analyses.review_id)
                                            Rows Removed by Join Filter: 38625463
                                            Buffers: shared hit=860467
                                            ->  Index Scan using ix_reviews_restaurant_id_reviewed_at on reviews  (cost=0.29..8.31 rows=1 width=18) (actual time=0.011..3.825 rows=2571 loops=1)
                                                  Index Cond: ((restaurant_id = 'd174aae5-3000-42d3-838f-32fabdac6786'::uuid) AND (reviewed_at >= '2026-11-01 00:00:00+00'::timestamp with time zone) AND (reviewed_at < '2026-12-01 00:00:00+00'::timestamp with time zone))
                                                  Buffers: shared hit=2519
                                            ->  Index Scan using idx_review_analyses_lookup on review_analyses  (cost=0.28..8.31 rows=1 width=32) (actual time=0.009..2.690 rows=15025 loops=2571)
                                                  Index Cond: (((provider_name)::text = 'inventado'::text) AND ((model_name)::text = 'inventado'::text) AND ((prompt_version)::text = 'v0'::text) AND ((status)::text = 'COMPLETED'::text))
                                                  Buffers: shared hit=857948
                                      ->  Bitmap Heap Scan on review_aspects  (cost=4.65..133.25 rows=1 width=94) (actual time=0.005..0.006 rows=1 loops=2571)
                                            Recheck Cond: (review_analyses.id = analysis_id)
                                            Filter: ((sentiment)::text = 'negative'::text)
                                            Heap Blocks: exact=1037
                                            Buffers: shared hit=6179
                                            ->  Bitmap Index Scan on ix_review_aspects_analysis_id  (cost=0.00..4.65 rows=49 width=0) (actual time=0.004..0.004 rows=1 loops=2571)
                                                  Index Cond: (analysis_id = review_analyses.id)
                                                  Buffers: shared hit=5142
Planning:
  Buffers: shared hit=103
Planning Time: 0.735 ms
Execution Time: 10644.127 ms
```

## Momento A: Críticas do mês anterior

```text
Sort  (cost=150.01..150.01 rows=1 width=186) (actual time=11276.932..11276.937 rows=6 loops=1)
  Sort Key: (count(*)) DESC, (avg(anon_1.rating)), (CASE anon_1.category WHEN 'food_quality'::text THEN 0 WHEN 'delivery'::text THEN 1 WHEN 'packaging'::text THEN 2 WHEN 'customer_service'::text THEN 3 WHEN 'price_value'::text THEN 4 WHEN 'other'::text THEN 5 ELSE NULL::integer END)
  Sort Method: quicksort  Memory: 25kB
  Buffers: shared hit=919716
  ->  GroupAggregate  (cost=149.94..150.00 rows=1 width=186) (actual time=11276.437..11276.926 rows=6 loops=1)
        Group Key: anon_1.category
        Buffers: shared hit=919716
        ->  Sort  (cost=149.94..149.95 rows=1 width=80) (actual time=11276.354..11276.476 rows=1686 loops=1)
              Sort Key: anon_1.category
              Sort Method: quicksort  Memory: 115kB
              Buffers: shared hit=919716
              ->  Subquery Scan on anon_1  (cost=149.90..149.93 rows=1 width=80) (actual time=11274.676..11275.829 rows=1686 loops=1)
                    Buffers: shared hit=919716
                    ->  GroupAggregate  (cost=149.90..149.92 rows=1 width=128) (actual time=11274.675..11275.626 rows=1686 loops=1)
                          Group Key: reviews.id, review_aspects.category
                          Buffers: shared hit=919716
                          ->  Sort  (cost=149.90..149.91 rows=1 width=96) (actual time=11274.666..11274.784 rows=1686 loops=1)
                                Sort Key: reviews.id, review_aspects.category
                                Sort Method: quicksort  Memory: 141kB
                                Buffers: shared hit=919716
                                ->  Nested Loop  (cost=5.22..149.89 rows=1 width=96) (actual time=0.979..11272.768 rows=1686 loops=1)
                                      Buffers: shared hit=919716
                                      ->  Nested Loop  (cost=0.57..16.63 rows=1 width=34) (actual time=0.173..11249.180 rows=2776 loops=1)
                                            Join Filter: (reviews.id = review_analyses.review_id)
                                            Rows Removed by Join Filter: 40975195
                                            Buffers: shared hit=913031
                                            ->  Index Scan using ix_reviews_restaurant_id_reviewed_at on reviews  (cost=0.29..8.31 rows=1 width=18) (actual time=0.034..4.071 rows=2776 loops=1)
                                                  Index Cond: ((restaurant_id = 'd174aae5-3000-42d3-838f-32fabdac6786'::uuid) AND (reviewed_at >= '2026-10-01 00:00:00+00'::timestamp with time zone) AND (reviewed_at < '2026-11-01 00:00:00+00'::timestamp with time zone))
                                                  Buffers: shared hit=2726
                                            ->  Index Scan using idx_review_analyses_lookup on review_analyses  (cost=0.28..8.31 rows=1 width=32) (actual time=0.009..2.646 rows=14762 loops=2776)
                                                  Index Cond: (((provider_name)::text = 'inventado'::text) AND ((model_name)::text = 'inventado'::text) AND ((prompt_version)::text = 'v0'::text) AND ((status)::text = 'COMPLETED'::text))
                                                  Buffers: shared hit=910305
                                      ->  Bitmap Heap Scan on review_aspects  (cost=4.65..133.25 rows=1 width=94) (actual time=0.005..0.005 rows=1 loops=2776)
                                            Recheck Cond: (review_analyses.id = analysis_id)
                                            Filter: ((sentiment)::text = 'negative'::text)
                                            Heap Blocks: exact=1133
                                            Buffers: shared hit=6685
                                            ->  Bitmap Index Scan on ix_review_aspects_analysis_id  (cost=0.00..4.65 rows=49 width=0) (actual time=0.004..0.004 rows=1 loops=2776)
                                                  Index Cond: (analysis_id = review_analyses.id)
                                                  Buffers: shared hit=5552
Planning Time: 0.470 ms
Execution Time: 11277.013 ms
```

## Momento A: Avaliações do mês

```text
Incremental Sort  (cost=166.61..166.65 rows=2 width=834) (actual time=10454.063..10454.069 rows=18 loops=1)
  Sort Key: review_aspects.category, (row_number() OVER (?))
  Presorted Key: review_aspects.category
  Full-sort Groups: 1  Sort Method: quicksort  Average Memory: 37kB  Peak Memory: 37kB
  Buffers: shared hit=871305
  ->  Nested Loop  (cost=158.54..166.60 rows=1 width=834) (actual time=10453.704..10454.043 rows=18 loops=1)
        Buffers: shared hit=871305
        ->  WindowAgg  (cost=158.25..158.28 rows=1 width=160) (actual time=10453.691..10453.982 rows=18 loops=1)
              Run Condition: (row_number() OVER (?) <= 3)
              Buffers: shared hit=871251
              ->  Sort  (cost=158.25..158.26 rows=1 width=152) (actual time=10453.683..10453.787 rows=1533 loops=1)
                    Sort Key: review_aspects.category, reviews_1.rating, reviews_1.reviewed_at DESC, reviews_1.id
                    Sort Method: quicksort  Memory: 276kB
                    Buffers: shared hit=871251
                    ->  Nested Loop  (cost=150.19..158.24 rows=1 width=152) (actual time=10445.330..10451.099 rows=1533 loops=1)
                          Buffers: shared hit=871245
                          ->  GroupAggregate  (cost=149.90..149.93 rows=1 width=128) (actual time=10445.295..10447.070 rows=1533 loops=1)
                                Group Key: reviews_2.id, review_aspects.category
                                Buffers: shared hit=866646
                                ->  Sort  (cost=149.90..149.91 rows=1 width=142) (actual time=10445.277..10445.446 rows=1533 loops=1)
                                      Sort Key: reviews_2.id, review_aspects.category, review_aspects.id
                                      Sort Method: quicksort  Memory: 216kB
                                      Buffers: shared hit=866646
                                      ->  Nested Loop  (cost=5.22..149.89 rows=1 width=142) (actual time=0.156..10443.121 rows=1533 loops=1)
                                            Buffers: shared hit=866646
                                            ->  Nested Loop  (cost=0.57..16.63 rows=1 width=32) (actual time=0.142..10417.952 rows=2571 loops=1)
                                                  Join Filter: (reviews_2.id = review_analyses.review_id)
                                                  Rows Removed by Join Filter: 38625463
                                                  Buffers: shared hit=860467
                                                  ->  Index Scan using ix_reviews_restaurant_id_reviewed_at on reviews reviews_2  (cost=0.29..8.31 rows=1 width=16) (actual time=0.017..3.805 rows=2571 loops=1)
                                                        Index Cond: ((restaurant_id = 'd174aae5-3000-42d3-838f-32fabdac6786'::uuid) AND (reviewed_at >= '2026-11-01 00:00:00+00'::timestamp with time zone) AND (reviewed_at < '2026-12-01 00:00:00+00'::timestamp with time zone))
                                                        Buffers: shared hit=2519
                                                  ->  Index Scan using idx_review_analyses_lookup on review_analyses  (cost=0.28..8.31 rows=1 width=32) (actual time=0.009..2.615 rows=15025 loops=2571)
                                                        Index Cond: (((provider_name)::text = 'inventado'::text) AND ((model_name)::text = 'inventado'::text) AND ((prompt_version)::text = 'v0'::text) AND ((status)::text = 'COMPLETED'::text))
                                                        Buffers: shared hit=857948
                                            ->  Bitmap Heap Scan on review_aspects  (cost=4.65..133.25 rows=1 width=142) (actual time=0.005..0.006 rows=1 loops=2571)
                                                  Recheck Cond: (review_analyses.id = analysis_id)
                                                  Filter: ((sentiment)::text = 'negative'::text)
                                                  Heap Blocks: exact=1037
                                                  Buffers: shared hit=6179
                                                  ->  Bitmap Index Scan on ix_review_aspects_analysis_id  (cost=0.00..4.65 rows=49 width=0) (actual time=0.004..0.004 rows=1 loops=2571)
                                                        Index Cond: (analysis_id = review_analyses.id)
                                                        Buffers: shared hit=5142
                          ->  Index Scan using pk_reviews on reviews reviews_1  (cost=0.29..8.30 rows=1 width=26) (actual time=0.002..0.002 rows=1 loops=1533)
                                Index Cond: (id = reviews_2.id)
                                Buffers: shared hit=4599
        ->  Index Scan using pk_reviews on reviews  (cost=0.29..8.30 rows=1 width=716) (actual time=0.003..0.003 rows=1 loops=18)
              Index Cond: (id = reviews_2.id)
              Buffers: shared hit=54
Planning:
  Buffers: shared hit=32
Planning Time: 0.632 ms
Execution Time: 10454.179 ms
```

## Momento B: Contagem por mês

```text
Sort  (cost=4971.96..4972.79 rows=332 width=24) (actual time=67.593..67.597 rows=11 loops=1)
  Sort Key: ((EXTRACT(year FROM timezone('UTC'::text, reviews.reviewed_at)))::integer) DESC, ((EXTRACT(month FROM timezone('UTC'::text, reviews.reviewed_at)))::integer) DESC
  Sort Method: quicksort  Memory: 25kB
  Buffers: shared hit=2774
  ->  HashAggregate  (cost=4949.76..4958.06 rows=332 width=24) (actual time=67.549..67.557 rows=11 loops=1)
        Group Key: (EXTRACT(year FROM timezone('UTC'::text, reviews.reviewed_at)))::integer, (EXTRACT(month FROM timezone('UTC'::text, reviews.reviewed_at)))::integer
        Batches: 1  Memory Usage: 37kB
        Buffers: shared hit=2771
        ->  Hash Left Join  (cost=1614.00..4649.76 rows=30000 width=24) (actual time=19.712..60.027 rows=30000 loops=1)
              Hash Cond: (reviews.id = review_analyses.review_id)
              Buffers: shared hit=2771
              ->  Seq Scan on reviews  (cost=0.00..2507.00 rows=30000 width=24) (actual time=0.007..6.847 rows=30000 loops=1)
                    Filter: (restaurant_id = 'd174aae5-3000-42d3-838f-32fabdac6786'::uuid)
                    Buffers: shared hit=2132
              ->  Hash  (cost=1239.00..1239.00 rows=30000 width=32) (actual time=19.512..19.513 rows=30000 loops=1)
                    Buckets: 32768  Batches: 1  Memory Usage: 2131kB
                    Buffers: shared hit=639
                    ->  Seq Scan on review_analyses  (cost=0.00..1239.00 rows=30000 width=32) (actual time=0.006..11.479 rows=30000 loops=1)
                          Filter: (((provider_name)::text = 'inventado'::text) AND ((model_name)::text = 'inventado'::text) AND ((prompt_version)::text = 'v0'::text) AND ((status)::text = 'COMPLETED'::text))
                          Buffers: shared hit=639
Planning:
  Buffers: shared hit=272
Planning Time: 1.028 ms
Execution Time: 67.747 ms
```

## Momento B: Críticas do mês

```text
Sort  (cost=4382.26..4382.76 rows=200 width=119) (actual time=25.187..25.192 rows=6 loops=1)
  Sort Key: (count(*)) DESC, (avg(reviews.rating)), (CASE review_aspects.category WHEN 'food_quality'::text THEN 0 WHEN 'delivery'::text THEN 1 WHEN 'packaging'::text THEN 2 WHEN 'customer_service'::text THEN 3 WHEN 'price_value'::text THEN 4 WHEN 'other'::text THEN 5 ELSE NULL::integer END)
  Sort Method: quicksort  Memory: 25kB
  Buffers: shared hit=2438
  ->  HashAggregate  (cost=4366.61..4374.61 rows=200 width=119) (actual time=25.154..25.166 rows=6 loops=1)
        Group Key: review_aspects.category
        Batches: 1  Memory Usage: 40kB
        Buffers: shared hit=2432
        ->  HashAggregate  (cost=4322.31..4338.42 rows=1611 width=61) (actual time=24.441..24.718 rows=1533 loops=1)
              Group Key: reviews.id, review_aspects.category
              Batches: 1  Memory Usage: 193kB
              Buffers: shared hit=2432
              ->  Hash Join  (cost=3727.71..4314.26 rows=1611 width=29) (actual time=17.538..23.766 rows=1533 loops=1)
                    Hash Cond: (review_aspects.analysis_id = review_analyses.id)
                    Buffers: shared hit=2432
                    ->  Seq Scan on review_aspects  (cost=0.00..502.95 rows=17996 width=27) (actual time=0.007..3.527 rows=17996 loops=1)
                          Filter: ((sentiment)::text = 'negative'::text)
                          Buffers: shared hit=278
                    ->  Hash  (cost=3694.14..3694.14 rows=2686 width=34) (actual time=17.515..17.517 rows=2571 loops=1)
                          Buckets: 4096  Batches: 1  Memory Usage: 198kB
                          Buffers: shared hit=2154
                          ->  Hash Join  (cost=2376.38..3694.14 rows=2686 width=34) (actual time=2.808..16.915 rows=2571 loops=1)
                                Hash Cond: (review_analyses.review_id = reviews.id)
                                Buffers: shared hit=2154
                                ->  Seq Scan on review_analyses  (cost=0.00..1239.00 rows=30000 width=32) (actual time=0.004..9.688 rows=30000 loops=1)
                                      Filter: (((provider_name)::text = 'inventado'::text) AND ((model_name)::text = 'inventado'::text) AND ((prompt_version)::text = 'v0'::text) AND ((status)::text = 'COMPLETED'::text))
                                      Buffers: shared hit=639
                                ->  Hash  (cost=2342.80..2342.80 rows=2686 width=18) (actual time=2.792..2.794 rows=2571 loops=1)
                                      Buckets: 4096  Batches: 1  Memory Usage: 158kB
                                      Buffers: shared hit=1515
                                      ->  Bitmap Heap Scan on reviews  (cost=50.53..2342.80 rows=2686 width=18) (actual time=0.574..2.289 rows=2571 loops=1)
                                            Recheck Cond: ((restaurant_id = 'd174aae5-3000-42d3-838f-32fabdac6786'::uuid) AND (reviewed_at >= '2026-11-01 00:00:00+00'::timestamp with time zone) AND (reviewed_at < '2026-12-01 00:00:00+00'::timestamp with time zone))
                                            Heap Blocks: exact=1510
                                            Buffers: shared hit=1515
                                            ->  Bitmap Index Scan on ix_reviews_restaurant_id_reviewed_at  (cost=0.00..49.86 rows=2686 width=0) (actual time=0.264..0.264 rows=2571 loops=1)
                                                  Index Cond: ((restaurant_id = 'd174aae5-3000-42d3-838f-32fabdac6786'::uuid) AND (reviewed_at >= '2026-11-01 00:00:00+00'::timestamp with time zone) AND (reviewed_at < '2026-12-01 00:00:00+00'::timestamp with time zone))
                                                  Buffers: shared hit=5
Planning:
  Buffers: shared hit=157
Planning Time: 1.111 ms
Execution Time: 25.277 ms
```

## Momento B: Críticas do mês anterior

```text
Sort  (cost=4392.32..4392.82 rows=200 width=119) (actual time=25.260..25.265 rows=6 loops=1)
  Sort Key: (count(*)) DESC, (avg(reviews.rating)), (CASE review_aspects.category WHEN 'food_quality'::text THEN 0 WHEN 'delivery'::text THEN 1 WHEN 'packaging'::text THEN 2 WHEN 'customer_service'::text THEN 3 WHEN 'price_value'::text THEN 4 WHEN 'other'::text THEN 5 ELSE NULL::integer END)
  Sort Method: quicksort  Memory: 25kB
  Buffers: shared hit=2491
  ->  HashAggregate  (cost=4376.67..4384.67 rows=200 width=119) (actual time=25.240..25.252 rows=6 loops=1)
        Group Key: review_aspects.category
        Batches: 1  Memory Usage: 40kB
        Buffers: shared hit=2491
        ->  HashAggregate  (cost=4330.47..4347.27 rows=1680 width=61) (actual time=24.459..24.761 rows=1686 loops=1)
              Group Key: reviews.id, review_aspects.category
              Batches: 1  Memory Usage: 193kB
              Buffers: shared hit=2491
              ->  Hash Join  (cost=3734.84..4322.07 rows=1680 width=29) (actual time=17.639..23.702 rows=1686 loops=1)
                    Hash Cond: (review_aspects.analysis_id = review_analyses.id)
                    Buffers: shared hit=2491
                    ->  Seq Scan on review_aspects  (cost=0.00..502.95 rows=17996 width=27) (actual time=0.007..3.265 rows=17996 loops=1)
                          Filter: ((sentiment)::text = 'negative'::text)
                          Buffers: shared hit=278
                    ->  Hash  (cost=3699.82..3699.82 rows=2801 width=34) (actual time=17.619..17.621 rows=2776 loops=1)
                          Buckets: 4096  Batches: 1  Memory Usage: 211kB
                          Buffers: shared hit=2213
                          ->  Hash Join  (cost=2382.06..3699.82 rows=2801 width=34) (actual time=3.023..16.969 rows=2776 loops=1)
                                Hash Cond: (review_analyses.review_id = reviews.id)
                                Buffers: shared hit=2213
                                ->  Seq Scan on review_analyses  (cost=0.00..1239.00 rows=30000 width=32) (actual time=0.004..9.462 rows=30000 loops=1)
                                      Filter: (((provider_name)::text = 'inventado'::text) AND ((model_name)::text = 'inventado'::text) AND ((prompt_version)::text = 'v0'::text) AND ((status)::text = 'COMPLETED'::text))
                                      Buffers: shared hit=639
                                ->  Hash  (cost=2347.05..2347.05 rows=2801 width=18) (actual time=3.005..3.006 rows=2776 loops=1)
                                      Buckets: 4096  Batches: 1  Memory Usage: 168kB
                                      Buffers: shared hit=1574
                                      ->  Bitmap Heap Scan on reviews  (cost=52.00..2347.05 rows=2801 width=18) (actual time=0.611..2.455 rows=2776 loops=1)
                                            Recheck Cond: ((restaurant_id = 'd174aae5-3000-42d3-838f-32fabdac6786'::uuid) AND (reviewed_at >= '2026-10-01 00:00:00+00'::timestamp with time zone) AND (reviewed_at < '2026-11-01 00:00:00+00'::timestamp with time zone))
                                            Heap Blocks: exact=1568
                                            Buffers: shared hit=1574
                                            ->  Bitmap Index Scan on ix_reviews_restaurant_id_reviewed_at  (cost=0.00..51.30 rows=2801 width=0) (actual time=0.298..0.299 rows=2776 loops=1)
                                                  Index Cond: ((restaurant_id = 'd174aae5-3000-42d3-838f-32fabdac6786'::uuid) AND (reviewed_at >= '2026-10-01 00:00:00+00'::timestamp with time zone) AND (reviewed_at < '2026-11-01 00:00:00+00'::timestamp with time zone))
                                                  Buffers: shared hit=6
Planning:
  Buffers: shared hit=24
Planning Time: 0.691 ms
Execution Time: 25.351 ms
```

## Momento B: Avaliações do mês

```text
Incremental Sort  (cost=7379.02..13225.60 rows=1611 width=591) (actual time=44.673..44.680 rows=18 loops=1)
  Sort Key: review_aspects.category, (row_number() OVER (?))
  Presorted Key: review_aspects.category
  Full-sort Groups: 1  Sort Method: quicksort  Average Memory: 37kB  Peak Memory: 37kB
  Buffers: shared hit=4630
  ->  Nested Loop  (cost=7349.76..13177.22 rows=1611 width=591) (actual time=44.285..44.640 rows=18 loops=1)
        Buffers: shared hit=4627
        ->  WindowAgg  (cost=7349.48..7389.75 rows=1611 width=93) (actual time=44.259..44.553 rows=18 loops=1)
              Run Condition: (row_number() OVER (?) <= 3)
              Buffers: shared hit=4573
              ->  Sort  (cost=7349.48..7353.50 rows=1611 width=85) (actual time=44.251..44.355 rows=1533 loops=1)
                    Sort Key: review_aspects.category, reviews_1.rating, reviews_1.reviewed_at DESC, reviews_1.id
                    Sort Method: quicksort  Memory: 276kB
                    Buffers: shared hit=4573
                    ->  Hash Join  (cost=7207.07..7263.66 rows=1611 width=85) (actual time=39.377..41.747 rows=1533 loops=1)
                          Hash Cond: (reviews_2.id = reviews_1.id)
                          Buffers: shared hit=4564
                          ->  GroupAggregate  (cost=4400.07..4436.32 rows=1611 width=61) (actual time=24.195..25.806 rows=1533 loops=1)
                                Group Key: reviews_2.id, review_aspects.category
                                Buffers: shared hit=2432
                                ->  Sort  (cost=4400.07..4404.10 rows=1611 width=85) (actual time=24.180..24.308 rows=1533 loops=1)
                                      Sort Key: reviews_2.id, review_aspects.category, review_aspects.id
                                      Sort Method: quicksort  Memory: 216kB
                                      Buffers: shared hit=2432
                                      ->  Hash Join  (cost=3727.71..4314.26 rows=1611 width=85) (actual time=17.452..23.284 rows=1533 loops=1)
                                            Hash Cond: (review_aspects.analysis_id = review_analyses.id)
                                            Buffers: shared hit=2432
                                            ->  Seq Scan on review_aspects  (cost=0.00..502.95 rows=17996 width=85) (actual time=0.008..3.227 rows=17996 loops=1)
                                                  Filter: ((sentiment)::text = 'negative'::text)
                                                  Buffers: shared hit=278
                                            ->  Hash  (cost=3694.14..3694.14 rows=2686 width=32) (actual time=17.399..17.402 rows=2571 loops=1)
                                                  Buckets: 4096  Batches: 1  Memory Usage: 193kB
                                                  Buffers: shared hit=2154
                                                  ->  Hash Join  (cost=2376.38..3694.14 rows=2686 width=32) (actual time=2.854..16.714 rows=2571 loops=1)
                                                        Hash Cond: (review_analyses.review_id = reviews_2.id)
                                                        Buffers: shared hit=2154
                                                        ->  Seq Scan on review_analyses  (cost=0.00..1239.00 rows=30000 width=32) (actual time=0.006..9.559 rows=30000 loops=1)
                                                              Filter: (((provider_name)::text = 'inventado'::text) AND ((model_name)::text = 'inventado'::text) AND ((prompt_version)::text = 'v0'::text) AND ((status)::text = 'COMPLETED'::text))
                                                              Buffers: shared hit=639
                                                        ->  Hash  (cost=2342.80..2342.80 rows=2686 width=16) (actual time=2.812..2.813 rows=2571 loops=1)
                                                              Buckets: 4096  Batches: 1  Memory Usage: 153kB
                                                              Buffers: shared hit=1515
                                                              ->  Bitmap Heap Scan on reviews reviews_2  (cost=50.53..2342.80 rows=2686 width=16) (actual time=0.676..2.280 rows=2571 loops=1)
                                                                    Recheck Cond: ((restaurant_id = 'd174aae5-3000-42d3-838f-32fabdac6786'::uuid) AND (reviewed_at >= '2026-11-01 00:00:00+00'::timestamp with time zone) AND (reviewed_at < '2026-12-01 00:00:00+00'::timestamp with time zone))
                                                                    Heap Blocks: exact=1510
                                                                    Buffers: shared hit=1515
                                                                    ->  Bitmap Index Scan on ix_reviews_restaurant_id_reviewed_at  (cost=0.00..49.86 rows=2686 width=0) (actual time=0.378..0.379 rows=2571 loops=1)
                                                                          Index Cond: ((restaurant_id = 'd174aae5-3000-42d3-838f-32fabdac6786'::uuid) AND (reviewed_at >= '2026-11-01 00:00:00+00'::timestamp with time zone) AND (reviewed_at < '2026-12-01 00:00:00+00'::timestamp with time zone))
                                                                          Buffers: shared hit=5
                          ->  Hash  (cost=2432.00..2432.00 rows=30000 width=26) (actual time=15.159..15.160 rows=30000 loops=1)
                                Buckets: 32768  Batches: 1  Memory Usage: 2131kB
                                Buffers: shared hit=2132
                                ->  Seq Scan on reviews reviews_1  (cost=0.00..2432.00 rows=30000 width=26) (actual time=0.006..7.642 rows=30000 loops=1)
                                      Buffers: shared hit=2132
        ->  Index Scan using pk_reviews on reviews  (cost=0.29..3.58 rows=1 width=540) (actual time=0.004..0.004 rows=1 loops=18)
              Index Cond: (id = reviews_2.id)
              Buffers: shared hit=54
Planning:
  Buffers: shared hit=75
Planning Time: 0.900 ms
Execution Time: 44.794 ms
```
