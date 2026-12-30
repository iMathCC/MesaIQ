# Planos de execução do relatório, com avaliações fictícias

30000 avaliações inventadas, em 11 meses. Nenhum plano foi guardado com avaliações reais. A leitura está no [resultado](REPORT.md).

## Momento A: Contagem por mês

```text
Sort  (cost=372.55..372.75 rows=83 width=24) (actual time=65.139..65.143 rows=11 loops=1)
  Sort Key: ((EXTRACT(year FROM timezone('UTC'::text, reviews.reviewed_at)))::integer) DESC, ((EXTRACT(month FROM timezone('UTC'::text, reviews.reviewed_at)))::integer) DESC
  Sort Method: quicksort  Memory: 25kB
  Buffers: shared hit=2837
  ->  HashAggregate  (cost=367.82..369.90 rows=83 width=24) (actual time=65.076..65.083 rows=11 loops=1)
        Group Key: (EXTRACT(year FROM timezone('UTC'::text, reviews.reviewed_at)))::integer, (EXTRACT(month FROM timezone('UTC'::text, reviews.reviewed_at)))::integer
        Batches: 1  Memory Usage: 24kB
        Buffers: shared hit=2834
        ->  Hash Left Join  (cost=13.44..366.75 rows=107 width=24) (actual time=17.930..57.628 rows=30000 loops=1)
              Hash Cond: (reviews.id = review_analyses.review_id)
              Buffers: shared hit=2834
              ->  Bitmap Heap Scan on reviews  (cost=5.12..356.55 rows=107 width=24) (actual time=2.472..9.189 rows=30000 loops=1)
                    Recheck Cond: (restaurant_id = '1fbb3e37-e631-4b4b-b833-f63fbaa0d13b'::uuid)
                    Heap Blocks: exact=2132
                    Buffers: shared hit=2169
                    ->  Bitmap Index Scan on ix_reviews_restaurant_id_reviewed_at  (cost=0.00..5.09 rows=107 width=0) (actual time=2.015..2.016 rows=30000 loops=1)
                          Index Cond: (restaurant_id = '1fbb3e37-e631-4b4b-b833-f63fbaa0d13b'::uuid)
                          Buffers: shared hit=37
              ->  Hash  (cost=8.31..8.31 rows=1 width=32) (actual time=15.428..15.429 rows=30000 loops=1)
                    Buckets: 32768 (originally 1024)  Batches: 1 (originally 1)  Memory Usage: 2131kB
                    Buffers: shared hit=665
                    ->  Index Scan using idx_review_analyses_lookup on review_analyses  (cost=0.28..8.31 rows=1 width=32) (actual time=0.030..7.833 rows=30000 loops=1)
                          Index Cond: (((provider_name)::text = 'inventado'::text) AND ((model_name)::text = 'inventado'::text) AND ((prompt_version)::text = 'v0'::text) AND ((status)::text = 'COMPLETED'::text))
                          Buffers: shared hit=665
Planning:
  Buffers: shared hit=251
Planning Time: 0.875 ms
Execution Time: 65.326 ms
```

## Momento A: Críticas do mês

```text
Sort  (cost=298.64..298.64 rows=1 width=186) (actual time=30.469..30.475 rows=6 loops=1)
  Sort Key: (count(*)) DESC, (avg(anon_1.rating)), (CASE anon_1.category WHEN 'food_quality'::text THEN 0 WHEN 'delivery'::text THEN 1 WHEN 'packaging'::text THEN 2 WHEN 'customer_service'::text THEN 3 WHEN 'price_value'::text THEN 4 WHEN 'other'::text THEN 5 ELSE NULL::integer END)
  Sort Method: quicksort  Memory: 25kB
  Buffers: shared hit=3493
  ->  GroupAggregate  (cost=298.57..298.63 rows=1 width=186) (actual time=30.140..30.452 rows=6 loops=1)
        Group Key: anon_1.category
        Buffers: shared hit=3487
        ->  Sort  (cost=298.57..298.58 rows=1 width=80) (actual time=30.068..30.174 rows=1533 loops=1)
              Sort Key: anon_1.category
              Sort Method: quicksort  Memory: 108kB
              Buffers: shared hit=3487
              ->  Subquery Scan on anon_1  (cost=298.53..298.56 rows=1 width=80) (actual time=28.479..29.542 rows=1533 loops=1)
                    Buffers: shared hit=3484
                    ->  GroupAggregate  (cost=298.53..298.55 rows=1 width=128) (actual time=28.478..29.349 rows=1533 loops=1)
                          Group Key: reviews.id, review_aspects.category
                          Buffers: shared hit=3484
                          ->  Sort  (cost=298.53..298.54 rows=1 width=96) (actual time=28.470..28.578 rows=1533 loops=1)
                                Sort Key: reviews.id, review_aspects.category
                                Sort Method: quicksort  Memory: 132kB
                                Buffers: shared hit=3484
                                ->  Hash Join  (cost=169.91..298.52 rows=1 width=96) (actual time=17.140..27.742 rows=1533 loops=1)
                                      Hash Cond: (review_analyses.review_id = reviews.id)
                                      Buffers: shared hit=3481
                                      ->  Hash Join  (cost=161.59..290.20 rows=1 width=94) (actual time=14.724..22.603 rows=17996 loops=1)
                                            Hash Cond: (review_aspects.analysis_id = review_analyses.id)
                                            Buffers: shared hit=962
                                            ->  Bitmap Heap Scan on review_aspects  (cost=153.27..281.75 rows=49 width=94) (actual time=0.732..3.198 rows=17996 loops=1)
                                                  Recheck Cond: ((sentiment)::text = 'negative'::text)
                                                  Heap Blocks: exact=278
                                                  Buffers: shared hit=297
                                                  ->  Bitmap Index Scan on ix_review_aspects_category_sentiment  (cost=0.00..153.26 rows=49 width=0) (actual time=0.674..0.675 rows=17996 loops=1)
                                                        Index Cond: ((sentiment)::text = 'negative'::text)
                                                        Buffers: shared hit=19
                                            ->  Hash  (cost=8.31..8.31 rows=1 width=32) (actual time=13.982..13.983 rows=30000 loops=1)
                                                  Buckets: 32768 (originally 1024)  Batches: 1 (originally 1)  Memory Usage: 2131kB
                                                  Buffers: shared hit=665
                                                  ->  Index Scan using idx_review_analyses_lookup on review_analyses  (cost=0.28..8.31 rows=1 width=32) (actual time=0.016..7.092 rows=30000 loops=1)
                                                        Index Cond: (((provider_name)::text = 'inventado'::text) AND ((model_name)::text = 'inventado'::text) AND ((prompt_version)::text = 'v0'::text) AND ((status)::text = 'COMPLETED'::text))
                                                        Buffers: shared hit=665
                                      ->  Hash  (cost=8.31..8.31 rows=1 width=18) (actual time=2.397..2.397 rows=2571 loops=1)
                                            Buckets: 4096 (originally 1024)  Batches: 1 (originally 1)  Memory Usage: 158kB
                                            Buffers: shared hit=2519
                                            ->  Index Scan using ix_reviews_restaurant_id_reviewed_at on reviews  (cost=0.29..8.31 rows=1 width=18) (actual time=0.013..1.872 rows=2571 loops=1)
                                                  Index Cond: ((restaurant_id = '1fbb3e37-e631-4b4b-b833-f63fbaa0d13b'::uuid) AND (reviewed_at >= '2026-11-01 00:00:00+00'::timestamp with time zone) AND (reviewed_at < '2026-12-01 00:00:00+00'::timestamp with time zone))
                                                  Buffers: shared hit=2519
Planning:
  Buffers: shared hit=103
Planning Time: 0.727 ms
Execution Time: 30.563 ms
```

## Momento A: Críticas do mês anterior

```text
Sort  (cost=298.64..298.64 rows=1 width=186) (actual time=30.642..30.647 rows=6 loops=1)
  Sort Key: (count(*)) DESC, (avg(anon_1.rating)), (CASE anon_1.category WHEN 'food_quality'::text THEN 0 WHEN 'delivery'::text THEN 1 WHEN 'packaging'::text THEN 2 WHEN 'customer_service'::text THEN 3 WHEN 'price_value'::text THEN 4 WHEN 'other'::text THEN 5 ELSE NULL::integer END)
  Sort Method: quicksort  Memory: 25kB
  Buffers: shared hit=3688
  ->  GroupAggregate  (cost=298.57..298.63 rows=1 width=186) (actual time=30.297..30.638 rows=6 loops=1)
        Group Key: anon_1.category
        Buffers: shared hit=3688
        ->  Sort  (cost=298.57..298.58 rows=1 width=80) (actual time=30.214..30.333 rows=1686 loops=1)
              Sort Key: anon_1.category
              Sort Method: quicksort  Memory: 115kB
              Buffers: shared hit=3688
              ->  Subquery Scan on anon_1  (cost=298.53..298.56 rows=1 width=80) (actual time=28.475..29.636 rows=1686 loops=1)
                    Buffers: shared hit=3688
                    ->  GroupAggregate  (cost=298.53..298.55 rows=1 width=128) (actual time=28.474..29.425 rows=1686 loops=1)
                          Group Key: reviews.id, review_aspects.category
                          Buffers: shared hit=3688
                          ->  Sort  (cost=298.53..298.54 rows=1 width=96) (actual time=28.466..28.584 rows=1686 loops=1)
                                Sort Key: reviews.id, review_aspects.category
                                Sort Method: quicksort  Memory: 141kB
                                Buffers: shared hit=3688
                                ->  Hash Join  (cost=169.91..298.52 rows=1 width=96) (actual time=17.261..27.684 rows=1686 loops=1)
                                      Hash Cond: (review_analyses.review_id = reviews.id)
                                      Buffers: shared hit=3688
                                      ->  Hash Join  (cost=161.59..290.20 rows=1 width=94) (actual time=14.664..22.349 rows=17996 loops=1)
                                            Hash Cond: (review_aspects.analysis_id = review_analyses.id)
                                            Buffers: shared hit=962
                                            ->  Bitmap Heap Scan on review_aspects  (cost=153.27..281.75 rows=49 width=94) (actual time=0.642..2.921 rows=17996 loops=1)
                                                  Recheck Cond: ((sentiment)::text = 'negative'::text)
                                                  Heap Blocks: exact=278
                                                  Buffers: shared hit=297
                                                  ->  Bitmap Index Scan on ix_review_aspects_category_sentiment  (cost=0.00..153.26 rows=49 width=0) (actual time=0.588..0.589 rows=17996 loops=1)
                                                        Index Cond: ((sentiment)::text = 'negative'::text)
                                                        Buffers: shared hit=19
                                            ->  Hash  (cost=8.31..8.31 rows=1 width=32) (actual time=14.011..14.013 rows=30000 loops=1)
                                                  Buckets: 32768 (originally 1024)  Batches: 1 (originally 1)  Memory Usage: 2131kB
                                                  Buffers: shared hit=665
                                                  ->  Index Scan using idx_review_analyses_lookup on review_analyses  (cost=0.28..8.31 rows=1 width=32) (actual time=0.017..7.096 rows=30000 loops=1)
                                                        Index Cond: (((provider_name)::text = 'inventado'::text) AND ((model_name)::text = 'inventado'::text) AND ((prompt_version)::text = 'v0'::text) AND ((status)::text = 'COMPLETED'::text))
                                                        Buffers: shared hit=665
                                      ->  Hash  (cost=8.31..8.31 rows=1 width=18) (actual time=2.582..2.583 rows=2776 loops=1)
                                            Buckets: 4096 (originally 1024)  Batches: 1 (originally 1)  Memory Usage: 168kB
                                            Buffers: shared hit=2726
                                            ->  Index Scan using ix_reviews_restaurant_id_reviewed_at on reviews  (cost=0.29..8.31 rows=1 width=18) (actual time=0.024..2.018 rows=2776 loops=1)
                                                  Index Cond: ((restaurant_id = '1fbb3e37-e631-4b4b-b833-f63fbaa0d13b'::uuid) AND (reviewed_at >= '2026-10-01 00:00:00+00'::timestamp with time zone) AND (reviewed_at < '2026-11-01 00:00:00+00'::timestamp with time zone))
                                                  Buffers: shared hit=2726
Planning Time: 0.461 ms
Execution Time: 30.730 ms
```

## Momento A: Avaliações do mês

```text
Sort  (cost=5148.97..5148.98 rows=1 width=834) (actual time=51.436..51.447 rows=18 loops=1)
  Sort Key: anon_1.category, anon_1."position"
  Sort Method: quicksort  Memory: 36kB
  Buffers: shared hit=7751
  ->  Hash Join  (cost=2723.80..5148.96 rows=1 width=834) (actual time=43.392..51.409 rows=18 loops=1)
        Hash Cond: (reviews.id = anon_1.id)
        Buffers: shared hit=7751
        ->  Seq Scan on reviews  (cost=0.00..2345.20 rows=21320 width=716) (actual time=0.004..4.587 rows=30000 loops=1)
              Buffers: shared hit=2132
        ->  Hash  (cost=2723.79..2723.79 rows=1 width=134) (actual time=43.348..43.357 rows=18 loops=1)
              Buckets: 1024  Batches: 1  Memory Usage: 11kB
              Buffers: shared hit=5619
              ->  Subquery Scan on anon_1  (cost=2723.75..2723.79 rows=1 width=134) (actual time=43.047..43.344 rows=18 loops=1)
                    Buffers: shared hit=5619
                    ->  WindowAgg  (cost=2723.75..2723.78 rows=1 width=160) (actual time=43.046..43.340 rows=18 loops=1)
                          Run Condition: (row_number() OVER (?) <= 3)
                          Buffers: shared hit=5619
                          ->  Sort  (cost=2723.75..2723.76 rows=1 width=152) (actual time=43.036..43.142 rows=1533 loops=1)
                                Sort Key: anon_2.category, reviews_1.rating, reviews_1.reviewed_at DESC, reviews_1.id
                                Sort Method: quicksort  Memory: 276kB
                                Buffers: shared hit=5619
                                ->  Hash Join  (cost=298.58..2723.74 rows=1 width=152) (actual time=31.064..40.485 rows=1533 loops=1)
                                      Hash Cond: (reviews_1.id = anon_2.id)
                                      Buffers: shared hit=5613
                                      ->  Seq Scan on reviews reviews_1  (cost=0.00..2345.20 rows=21320 width=26) (actual time=0.001..4.762 rows=30000 loops=1)
                                            Buffers: shared hit=2132
                                      ->  Hash  (cost=298.57..298.57 rows=1 width=126) (actual time=31.047..31.053 rows=1533 loops=1)
                                            Buckets: 2048 (originally 1024)  Batches: 1 (originally 1)  Memory Usage: 208kB
                                            Buffers: shared hit=3481
                                            ->  Subquery Scan on anon_2  (cost=298.53..298.57 rows=1 width=126) (actual time=28.638..30.487 rows=1533 loops=1)
                                                  Buffers: shared hit=3481
                                                  ->  GroupAggregate  (cost=298.53..298.56 rows=1 width=128) (actual time=28.637..30.283 rows=1533 loops=1)
                                                        Group Key: reviews_2.id, review_aspects.category
                                                        Buffers: shared hit=3481
                                                        ->  Sort  (cost=298.53..298.54 rows=1 width=142) (actual time=28.622..28.763 rows=1533 loops=1)
                                                              Sort Key: reviews_2.id, review_aspects.category, review_aspects.id
                                                              Sort Method: quicksort  Memory: 216kB
                                                              Buffers: shared hit=3481
                                                              ->  Hash Join  (cost=169.91..298.52 rows=1 width=142) (actual time=17.034..27.769 rows=1533 loops=1)
                                                                    Hash Cond: (review_analyses.review_id = reviews_2.id)
                                                                    Buffers: shared hit=3481
                                                                    ->  Hash Join  (cost=161.59..290.20 rows=1 width=142) (actual time=14.739..22.839 rows=17996 loops=1)
                                                                          Hash Cond: (review_aspects.analysis_id = review_analyses.id)
                                                                          Buffers: shared hit=962
                                                                          ->  Bitmap Heap Scan on review_aspects  (cost=153.27..281.75 rows=49 width=142) (actual time=0.665..3.005 rows=17996 loops=1)
                                                                                Recheck Cond: ((sentiment)::text = 'negative'::text)
                                                                                Heap Blocks: exact=278
                                                                                Buffers: shared hit=297
                                                                                ->  Bitmap Index Scan on ix_review_aspects_category_sentiment  (cost=0.00..153.26 rows=49 width=0) (actual time=0.610..0.610 rows=17996 loops=1)
                                                                                      Index Cond: ((sentiment)::text = 'negative'::text)
                                                                                      Buffers: shared hit=19
                                                                          ->  Hash  (cost=8.31..8.31 rows=1 width=32) (actual time=14.065..14.066 rows=30000 loops=1)
                                                                                Buckets: 32768 (originally 1024)  Batches: 1 (originally 1)  Memory Usage: 2131kB
                                                                                Buffers: shared hit=665
                                                                                ->  Index Scan using idx_review_analyses_lookup on review_analyses  (cost=0.28..8.31 rows=1 width=32) (actual time=0.016..7.082 rows=30000 loops=1)
                                                                                      Index Cond: (((provider_name)::text = 'inventado'::text) AND ((model_name)::text = 'inventado'::text) AND ((prompt_version)::text = 'v0'::text) AND ((status)::text = 'COMPLETED'::text))
                                                                                      Buffers: shared hit=665
                                                                    ->  Hash  (cost=8.31..8.31 rows=1 width=16) (actual time=2.277..2.278 rows=2571 loops=1)
                                                                          Buckets: 4096 (originally 1024)  Batches: 1 (originally 1)  Memory Usage: 153kB
                                                                          Buffers: shared hit=2519
                                                                          ->  Index Scan using ix_reviews_restaurant_id_reviewed_at on reviews reviews_2  (cost=0.29..8.31 rows=1 width=16) (actual time=0.012..1.754 rows=2571 loops=1)
                                                                                Index Cond: ((restaurant_id = '1fbb3e37-e631-4b4b-b833-f63fbaa0d13b'::uuid) AND (reviewed_at >= '2026-11-01 00:00:00+00'::timestamp with time zone) AND (reviewed_at < '2026-12-01 00:00:00+00'::timestamp with time zone))
                                                                                Buffers: shared hit=2519
Planning:
  Buffers: shared hit=32
Planning Time: 0.635 ms
Execution Time: 51.567 ms
```

## Momento B: Contagem por mês

```text
Sort  (cost=4971.96..4972.79 rows=332 width=24) (actual time=65.807..65.811 rows=11 loops=1)
  Sort Key: ((EXTRACT(year FROM timezone('UTC'::text, reviews.reviewed_at)))::integer) DESC, ((EXTRACT(month FROM timezone('UTC'::text, reviews.reviewed_at)))::integer) DESC
  Sort Method: quicksort  Memory: 25kB
  Buffers: shared hit=2774
  ->  HashAggregate  (cost=4949.76..4958.06 rows=332 width=24) (actual time=65.761..65.768 rows=11 loops=1)
        Group Key: (EXTRACT(year FROM timezone('UTC'::text, reviews.reviewed_at)))::integer, (EXTRACT(month FROM timezone('UTC'::text, reviews.reviewed_at)))::integer
        Batches: 1  Memory Usage: 37kB
        Buffers: shared hit=2771
        ->  Hash Left Join  (cost=1614.00..4649.76 rows=30000 width=24) (actual time=19.142..58.437 rows=30000 loops=1)
              Hash Cond: (reviews.id = review_analyses.review_id)
              Buffers: shared hit=2771
              ->  Seq Scan on reviews  (cost=0.00..2507.00 rows=30000 width=24) (actual time=0.007..6.826 rows=30000 loops=1)
                    Filter: (restaurant_id = '1fbb3e37-e631-4b4b-b833-f63fbaa0d13b'::uuid)
                    Buffers: shared hit=2132
              ->  Hash  (cost=1239.00..1239.00 rows=30000 width=32) (actual time=18.937..18.938 rows=30000 loops=1)
                    Buckets: 32768  Batches: 1  Memory Usage: 2131kB
                    Buffers: shared hit=639
                    ->  Seq Scan on review_analyses  (cost=0.00..1239.00 rows=30000 width=32) (actual time=0.005..11.471 rows=30000 loops=1)
                          Filter: (((provider_name)::text = 'inventado'::text) AND ((model_name)::text = 'inventado'::text) AND ((prompt_version)::text = 'v0'::text) AND ((status)::text = 'COMPLETED'::text))
                          Buffers: shared hit=639
Planning:
  Buffers: shared hit=272
Planning Time: 1.028 ms
Execution Time: 65.969 ms
```

## Momento B: Críticas do mês

```text
Sort  (cost=4382.26..4382.76 rows=200 width=119) (actual time=24.917..24.922 rows=6 loops=1)
  Sort Key: (count(*)) DESC, (avg(reviews.rating)), (CASE review_aspects.category WHEN 'food_quality'::text THEN 0 WHEN 'delivery'::text THEN 1 WHEN 'packaging'::text THEN 2 WHEN 'customer_service'::text THEN 3 WHEN 'price_value'::text THEN 4 WHEN 'other'::text THEN 5 ELSE NULL::integer END)
  Sort Method: quicksort  Memory: 25kB
  Buffers: shared hit=2438
  ->  HashAggregate  (cost=4366.61..4374.61 rows=200 width=119) (actual time=24.885..24.898 rows=6 loops=1)
        Group Key: review_aspects.category
        Batches: 1  Memory Usage: 40kB
        Buffers: shared hit=2432
        ->  HashAggregate  (cost=4322.31..4338.42 rows=1611 width=61) (actual time=24.164..24.450 rows=1533 loops=1)
              Group Key: reviews.id, review_aspects.category
              Batches: 1  Memory Usage: 193kB
              Buffers: shared hit=2432
              ->  Hash Join  (cost=3727.71..4314.26 rows=1611 width=29) (actual time=17.381..23.476 rows=1533 loops=1)
                    Hash Cond: (review_aspects.analysis_id = review_analyses.id)
                    Buffers: shared hit=2432
                    ->  Seq Scan on review_aspects  (cost=0.00..502.95 rows=17996 width=27) (actual time=0.007..3.471 rows=17996 loops=1)
                          Filter: ((sentiment)::text = 'negative'::text)
                          Buffers: shared hit=278
                    ->  Hash  (cost=3694.14..3694.14 rows=2686 width=34) (actual time=17.360..17.362 rows=2571 loops=1)
                          Buckets: 4096  Batches: 1  Memory Usage: 198kB
                          Buffers: shared hit=2154
                          ->  Hash Join  (cost=2376.38..3694.14 rows=2686 width=34) (actual time=2.849..16.780 rows=2571 loops=1)
                                Hash Cond: (review_analyses.review_id = reviews.id)
                                Buffers: shared hit=2154
                                ->  Seq Scan on review_analyses  (cost=0.00..1239.00 rows=30000 width=32) (actual time=0.005..9.451 rows=30000 loops=1)
                                      Filter: (((provider_name)::text = 'inventado'::text) AND ((model_name)::text = 'inventado'::text) AND ((prompt_version)::text = 'v0'::text) AND ((status)::text = 'COMPLETED'::text))
                                      Buffers: shared hit=639
                                ->  Hash  (cost=2342.80..2342.80 rows=2686 width=18) (actual time=2.832..2.834 rows=2571 loops=1)
                                      Buckets: 4096  Batches: 1  Memory Usage: 158kB
                                      Buffers: shared hit=1515
                                      ->  Bitmap Heap Scan on reviews  (cost=50.53..2342.80 rows=2686 width=18) (actual time=0.572..2.319 rows=2571 loops=1)
                                            Recheck Cond: ((restaurant_id = '1fbb3e37-e631-4b4b-b833-f63fbaa0d13b'::uuid) AND (reviewed_at >= '2026-11-01 00:00:00+00'::timestamp with time zone) AND (reviewed_at < '2026-12-01 00:00:00+00'::timestamp with time zone))
                                            Heap Blocks: exact=1510
                                            Buffers: shared hit=1515
                                            ->  Bitmap Index Scan on ix_reviews_restaurant_id_reviewed_at  (cost=0.00..49.86 rows=2686 width=0) (actual time=0.277..0.277 rows=2571 loops=1)
                                                  Index Cond: ((restaurant_id = '1fbb3e37-e631-4b4b-b833-f63fbaa0d13b'::uuid) AND (reviewed_at >= '2026-11-01 00:00:00+00'::timestamp with time zone) AND (reviewed_at < '2026-12-01 00:00:00+00'::timestamp with time zone))
                                                  Buffers: shared hit=5
Planning:
  Buffers: shared hit=157
Planning Time: 1.078 ms
Execution Time: 25.009 ms
```

## Momento B: Críticas do mês anterior

```text
Sort  (cost=4392.32..4392.82 rows=200 width=119) (actual time=25.468..25.472 rows=6 loops=1)
  Sort Key: (count(*)) DESC, (avg(reviews.rating)), (CASE review_aspects.category WHEN 'food_quality'::text THEN 0 WHEN 'delivery'::text THEN 1 WHEN 'packaging'::text THEN 2 WHEN 'customer_service'::text THEN 3 WHEN 'price_value'::text THEN 4 WHEN 'other'::text THEN 5 ELSE NULL::integer END)
  Sort Method: quicksort  Memory: 25kB
  Buffers: shared hit=2491
  ->  HashAggregate  (cost=4376.67..4384.67 rows=200 width=119) (actual time=25.449..25.460 rows=6 loops=1)
        Group Key: review_aspects.category
        Batches: 1  Memory Usage: 40kB
        Buffers: shared hit=2491
        ->  HashAggregate  (cost=4330.47..4347.27 rows=1680 width=61) (actual time=24.651..24.968 rows=1686 loops=1)
              Group Key: reviews.id, review_aspects.category
              Batches: 1  Memory Usage: 193kB
              Buffers: shared hit=2491
              ->  Hash Join  (cost=3734.84..4322.07 rows=1680 width=29) (actual time=17.969..23.912 rows=1686 loops=1)
                    Hash Cond: (review_aspects.analysis_id = review_analyses.id)
                    Buffers: shared hit=2491
                    ->  Seq Scan on review_aspects  (cost=0.00..502.95 rows=17996 width=27) (actual time=0.007..3.287 rows=17996 loops=1)
                          Filter: ((sentiment)::text = 'negative'::text)
                          Buffers: shared hit=278
                    ->  Hash  (cost=3699.82..3699.82 rows=2801 width=34) (actual time=17.949..17.951 rows=2776 loops=1)
                          Buckets: 4096  Batches: 1  Memory Usage: 211kB
                          Buffers: shared hit=2213
                          ->  Hash Join  (cost=2382.06..3699.82 rows=2801 width=34) (actual time=3.009..17.315 rows=2776 loops=1)
                                Hash Cond: (review_analyses.review_id = reviews.id)
                                Buffers: shared hit=2213
                                ->  Seq Scan on review_analyses  (cost=0.00..1239.00 rows=30000 width=32) (actual time=0.004..9.658 rows=30000 loops=1)
                                      Filter: (((provider_name)::text = 'inventado'::text) AND ((model_name)::text = 'inventado'::text) AND ((prompt_version)::text = 'v0'::text) AND ((status)::text = 'COMPLETED'::text))
                                      Buffers: shared hit=639
                                ->  Hash  (cost=2347.05..2347.05 rows=2801 width=18) (actual time=2.992..2.992 rows=2776 loops=1)
                                      Buckets: 4096  Batches: 1  Memory Usage: 168kB
                                      Buffers: shared hit=1574
                                      ->  Bitmap Heap Scan on reviews  (cost=52.00..2347.05 rows=2801 width=18) (actual time=0.622..2.444 rows=2776 loops=1)
                                            Recheck Cond: ((restaurant_id = '1fbb3e37-e631-4b4b-b833-f63fbaa0d13b'::uuid) AND (reviewed_at >= '2026-10-01 00:00:00+00'::timestamp with time zone) AND (reviewed_at < '2026-11-01 00:00:00+00'::timestamp with time zone))
                                            Heap Blocks: exact=1568
                                            Buffers: shared hit=1574
                                            ->  Bitmap Index Scan on ix_reviews_restaurant_id_reviewed_at  (cost=0.00..51.30 rows=2801 width=0) (actual time=0.302..0.302 rows=2776 loops=1)
                                                  Index Cond: ((restaurant_id = '1fbb3e37-e631-4b4b-b833-f63fbaa0d13b'::uuid) AND (reviewed_at >= '2026-10-01 00:00:00+00'::timestamp with time zone) AND (reviewed_at < '2026-11-01 00:00:00+00'::timestamp with time zone))
                                                  Buffers: shared hit=6
Planning:
  Buffers: shared hit=24
Planning Time: 0.650 ms
Execution Time: 25.571 ms
```

## Momento B: Avaliações do mês

```text
Sort  (cost=14502.91..14506.93 rows=1611 width=591) (actual time=75.029..75.040 rows=18 loops=1)
  Sort Key: anon_1.category, anon_1."position"
  Sort Method: quicksort  Memory: 36kB
  Buffers: shared hit=6708, temp read=1553 written=1553
  ->  Hash Join  (cost=12237.48..14417.09 rows=1611 width=591) (actual time=66.595..74.988 rows=18 loops=1)
        Hash Cond: (anon_1.id = reviews.id)
        Buffers: shared hit=6705, temp read=1553 written=1553
        ->  Subquery Scan on anon_1  (cost=7349.48..7405.86 rows=1611 width=67) (actual time=44.675..44.973 rows=18 loops=1)
              Buffers: shared hit=4573
              ->  WindowAgg  (cost=7349.48..7389.75 rows=1611 width=93) (actual time=44.673..44.967 rows=18 loops=1)
                    Run Condition: (row_number() OVER (?) <= 3)
                    Buffers: shared hit=4573
                    ->  Sort  (cost=7349.48..7353.50 rows=1611 width=85) (actual time=44.666..44.771 rows=1533 loops=1)
                          Sort Key: review_aspects.category, reviews_1.rating, reviews_1.reviewed_at DESC, reviews_1.id
                          Sort Method: quicksort  Memory: 276kB
                          Buffers: shared hit=4573
                          ->  Hash Join  (cost=7207.07..7263.66 rows=1611 width=85) (actual time=39.921..42.163 rows=1533 loops=1)
                                Hash Cond: (reviews_2.id = reviews_1.id)
                                Buffers: shared hit=4564
                                ->  GroupAggregate  (cost=4400.07..4436.32 rows=1611 width=61) (actual time=24.256..25.881 rows=1533 loops=1)
                                      Group Key: reviews_2.id, review_aspects.category
                                      Buffers: shared hit=2432
                                      ->  Sort  (cost=4400.07..4404.10 rows=1611 width=85) (actual time=24.241..24.364 rows=1533 loops=1)
                                            Sort Key: reviews_2.id, review_aspects.category, review_aspects.id
                                            Sort Method: quicksort  Memory: 216kB
                                            Buffers: shared hit=2432
                                            ->  Hash Join  (cost=3727.71..4314.26 rows=1611 width=85) (actual time=17.458..23.349 rows=1533 loops=1)
                                                  Hash Cond: (review_aspects.analysis_id = review_analyses.id)
                                                  Buffers: shared hit=2432
                                                  ->  Seq Scan on review_aspects  (cost=0.00..502.95 rows=17996 width=85) (actual time=0.010..3.217 rows=17996 loops=1)
                                                        Filter: ((sentiment)::text = 'negative'::text)
                                                        Buffers: shared hit=278
                                                  ->  Hash  (cost=3694.14..3694.14 rows=2686 width=32) (actual time=17.408..17.412 rows=2571 loops=1)
                                                        Buckets: 4096  Batches: 1  Memory Usage: 193kB
                                                        Buffers: shared hit=2154
                                                        ->  Hash Join  (cost=2376.38..3694.14 rows=2686 width=32) (actual time=2.960..16.729 rows=2571 loops=1)
                                                              Hash Cond: (review_analyses.review_id = reviews_2.id)
                                                              Buffers: shared hit=2154
                                                              ->  Seq Scan on review_analyses  (cost=0.00..1239.00 rows=30000 width=32) (actual time=0.005..9.494 rows=30000 loops=1)
                                                                    Filter: (((provider_name)::text = 'inventado'::text) AND ((model_name)::text = 'inventado'::text) AND ((prompt_version)::text = 'v0'::text) AND ((status)::text = 'COMPLETED'::text))
                                                                    Buffers: shared hit=639
                                                              ->  Hash  (cost=2342.80..2342.80 rows=2686 width=16) (actual time=2.915..2.917 rows=2571 loops=1)
                                                                    Buckets: 4096  Batches: 1  Memory Usage: 153kB
                                                                    Buffers: shared hit=1515
                                                                    ->  Bitmap Heap Scan on reviews reviews_2  (cost=50.53..2342.80 rows=2686 width=16) (actual time=0.676..2.299 rows=2571 loops=1)
                                                                          Recheck Cond: ((restaurant_id = '1fbb3e37-e631-4b4b-b833-f63fbaa0d13b'::uuid) AND (reviewed_at >= '2026-11-01 00:00:00+00'::timestamp with time zone) AND (reviewed_at < '2026-12-01 00:00:00+00'::timestamp with time zone))
                                                                          Heap Blocks: exact=1510
                                                                          Buffers: shared hit=1515
                                                                          ->  Bitmap Index Scan on ix_reviews_restaurant_id_reviewed_at  (cost=0.00..49.86 rows=2686 width=0) (actual time=0.367..0.367 rows=2571 loops=1)
                                                                                Index Cond: ((restaurant_id = '1fbb3e37-e631-4b4b-b833-f63fbaa0d13b'::uuid) AND (reviewed_at >= '2026-11-01 00:00:00+00'::timestamp with time zone) AND (reviewed_at < '2026-12-01 00:00:00+00'::timestamp with time zone))
                                                                                Buffers: shared hit=5
                                ->  Hash  (cost=2432.00..2432.00 rows=30000 width=26) (actual time=15.499..15.499 rows=30000 loops=1)
                                      Buckets: 32768  Batches: 1  Memory Usage: 2131kB
                                      Buffers: shared hit=2132
                                      ->  Seq Scan on reviews reviews_1  (cost=0.00..2432.00 rows=30000 width=26) (actual time=0.008..7.573 rows=30000 loops=1)
                                            Buffers: shared hit=2132
        ->  Hash  (cost=2432.00..2432.00 rows=30000 width=540) (actual time=21.738..21.739 rows=30000 loops=1)
              Buckets: 16384  Batches: 4  Memory Usage: 4373kB
              Buffers: shared hit=2132, temp written=1547
              ->  Seq Scan on reviews  (cost=0.00..2432.00 rows=30000 width=540) (actual time=0.004..5.098 rows=30000 loops=1)
                    Buffers: shared hit=2132
Planning:
  Buffers: shared hit=75
Planning Time: 0.895 ms
Execution Time: 75.230 ms
```
