/*
  Аттестационная работа, часть 1
  Запросы для просмотра и проверки данных

  База: electronics_manufacturing_attestation
  Схема: pcb_production
  Основная витрина: ml_board_risk_after_first_aoi

  Перед выполнением восстановите приложенную резервную копию PostgreSQL.
*/

-- 1. Общий объем аналитической выборки
SELECT
    COUNT(*) AS board_count,
    COUNT(DISTINCT batch_number) AS batch_count,
    COUNT(DISTINCT product_code) AS product_count,
    SUM(target_future_rework) AS rework_count,
    ROUND(100.0 * AVG(target_future_rework), 2) AS rework_share_pct
FROM pcb_production.ml_board_risk_after_first_aoi;

-- 2. Распределение целевой переменной
SELECT
    target_future_rework,
    COUNT(*) AS board_count,
    ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 2) AS board_share_pct
FROM pcb_production.ml_board_risk_after_first_aoi
GROUP BY target_future_rework
ORDER BY target_future_rework;

-- 3. Проверка пропусков в показателе истории длительности
SELECT
    COUNT(*) FILTER (WHERE prior_avg_op_duration_min IS NULL) AS missing_count,
    ROUND(
        100.0 * COUNT(*) FILTER (WHERE prior_avg_op_duration_min IS NULL) / COUNT(*),
        2
    ) AS missing_share_pct
FROM pcb_production.ml_board_risk_after_first_aoi;

-- 4. Доля последующей доработки в зависимости от качества лота материалов
SELECT
    has_problem_material_lot,
    COUNT(*) AS board_count,
    SUM(target_future_rework) AS rework_count,
    ROUND(100.0 * AVG(target_future_rework), 2) AS rework_share_pct
FROM pcb_production.ml_board_risk_after_first_aoi
GROUP BY has_problem_material_lot
ORDER BY has_problem_material_lot;

-- 5. Доля последующей доработки в зависимости от ошибок питателей
SELECT
    (batch_feeder_errors_before_pred > 0)::integer AS has_feeder_errors,
    COUNT(*) AS board_count,
    SUM(target_future_rework) AS rework_count,
    ROUND(100.0 * AVG(target_future_rework), 2) AS rework_share_pct
FROM pcb_production.ml_board_risk_after_first_aoi
GROUP BY has_feeder_errors
ORDER BY has_feeder_errors;

-- 6. Сравнение обезличенных видов изделий
SELECT
    product_code,
    COUNT(*) AS board_count,
    SUM(target_future_rework) AS rework_count,
    ROUND(100.0 * AVG(target_future_rework), 2) AS rework_share_pct
FROM pcb_production.ml_board_risk_after_first_aoi
GROUP BY product_code
ORDER BY rework_share_pct DESC;

-- 7. Пример строк ML-выборки
SELECT *
FROM pcb_production.ml_board_risk_after_first_aoi
ORDER BY prediction_timestamp, board_id
LIMIT 20;

