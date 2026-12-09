-- Запускать в восстановленной учебной базе из первой части.
-- Все новые объекты создаются в схеме attestation_v2.
BEGIN;

CREATE SCHEMA IF NOT EXISTS attestation_v2;

CREATE OR REPLACE VIEW attestation_v2.board_risk_after_first_aoi AS
WITH early_inspections AS (
    SELECT c.board_id, i.aoi_inspection_id, i.step_event_id
    FROM pcb_production.v_board_first_aoi_cycle c
    JOIN pcb_production.aoi_inspections i
        ON i.board_id = c.board_id
        AND i.route_step_id = c.route_step_id
        AND i.inspected_at <= c.first_aoi_cycle_end_at
),
early_defects AS (
    SELECT
        i.board_id,
        COUNT(*) FILTER (WHERE t.defect_code = 'MISSING') AS aoi_missing_count,
        COUNT(*) FILTER (WHERE t.defect_code = 'SHIFT') AS aoi_shift_count,
        COUNT(*) FILTER (WHERE t.defect_code = 'BRIDGE') AS aoi_bridge_count,
        COUNT(DISTINCT NULLIF(TRIM(d.component_designator), '')) AS aoi_position_count
    FROM early_inspections i
    JOIN pcb_production.aoi_defects d ON d.aoi_inspection_id = i.aoi_inspection_id
    JOIN pcb_production.aoi_defect_types t ON t.aoi_defect_type_id = d.aoi_defect_type_id
    GROUP BY i.board_id
),
timed_steps AS (
    SELECT DISTINCT i.board_id, e.step_event_id, e.started_at, e.ended_at
    FROM early_inspections i
    JOIN pcb_production.board_step_events e
        ON e.step_event_id = i.step_event_id AND e.board_id = i.board_id
    JOIN pcb_production.v_board_first_aoi_cycle c ON c.board_id = i.board_id
    WHERE e.ended_at <= c.first_aoi_cycle_end_at
      AND e.started_at <= e.ended_at
),
inspection_duration AS (
    SELECT board_id,
           SUM(EXTRACT(EPOCH FROM (ended_at - started_at))) AS aoi_recorded_step_seconds
    FROM timed_steps
    GROUP BY board_id
)
SELECT
    b.board_id, b.serial_number, b.batch_number, b.prediction_timestamp,
    b.first_aoi_had_ng, b.first_aoi_defect_count,
    b.batch_feeder_errors_before_pred, b.recent_changeover_flag,
    b.solder_defect_count, b.product_code, b.product_version,
    b.is_first_batch_for_version, b.avg_op_duration_min,
    b.prior_boards_in_batch, b.prior_board_ng_rate,
    COALESCE(d.aoi_missing_count, 0) AS aoi_missing_count,
    COALESCE(d.aoi_shift_count, 0) AS aoi_shift_count,
    COALESCE(d.aoi_bridge_count, 0) AS aoi_bridge_count,
    COALESCE(d.aoi_position_count, 0) AS aoi_position_count,
    s.aoi_recorded_step_seconds,
    b.target_future_rework
FROM pcb_production.ml_board_risk_after_first_aoi b
LEFT JOIN early_defects d ON d.board_id = b.board_id
LEFT JOIN inspection_duration s ON s.board_id = b.board_id;

COMMENT ON VIEW attestation_v2.board_risk_after_first_aoi IS
    'Учебная витрина уровня платы. Доступность реальных аналогов полей проверяется отдельно.';

COMMIT;

SELECT COUNT(*) AS boards, COUNT(DISTINCT board_id) AS unique_boards,
       COUNT(DISTINCT batch_number) AS batches,
       SUM(target_future_rework) AS later_rework
FROM attestation_v2.board_risk_after_first_aoi;
