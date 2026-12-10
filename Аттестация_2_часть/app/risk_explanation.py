import json
from math import isclose

YES_NO = {True: "Да", False: "Нет"}

LABELS = {
    "first_aoi_had_ng": "Отрицательная попытка АОИ",
    "first_aoi_defect_count": "Замечания первого АОИ",
    "batch_feeder_errors_before_pred": "Ошибки питателей по партии",
    "recent_changeover_flag": "Недавняя переналадка",
    "solder_defect_count": "Замечания по пайке",
    "product_code": "Изделие",
    "product_version": "Версия изделия",
    "is_first_batch_for_version": "Первая партия этой версии",
    "avg_op_duration_min": "Среднее время операции",
    "prior_boards_in_batch": "Предыдущие платы партии",
    "prior_board_ng_rate": "Доля NG среди предыдущих плат",
    "aoi_missing_count": "Замечания об отсутствии компонента",
    "aoi_shift_count": "Замечания о смещении",
    "aoi_bridge_count": "Замечания о перемычке припоя",
    "aoi_position_count": "Затронутые позиции",
    "aoi_recorded_step_seconds": "Длительность первого АОИ",
}


def load_explanations(directory):
    path = directory / "explanations.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def board_why(board, payload):
    if not payload or board["serial"] not in payload["boards"]:
        return None
    baseline = payload["baseline"]
    contributions = dict(zip(payload["features"], payload["boards"][board["serial"]], strict=True))
    if not isclose(baseline + sum(contributions.values()), board["risk"], rel_tol=0, abs_tol=2e-8):
        return None

    values = {
        "first_aoi_had_ng": "Была" if board["ng"] else "Не было",
        "first_aoi_defect_count": board["defects"],
        "batch_feeder_errors_before_pred": board["feeder"],
        "recent_changeover_flag": YES_NO[board["changeover"]],
        "solder_defect_count": board["solder"],
        "product_code": board["product"],
        "product_version": board["version"],
        "is_first_batch_for_version": YES_NO[board["first_version"]],
        "avg_op_duration_min": f"{board['average_minutes']:.2f} мин".replace(".", ","),
        "prior_boards_in_batch": f"{board['previous']} до этой платы",
        "prior_board_ng_rate": (
            f"{board['previous_ng']:.1%}".replace(".", ",") if board["previous"] else "Нет истории"
        ),
        "aoi_missing_count": board["missing"],
        "aoi_shift_count": board["shift"],
        "aoi_bridge_count": board["bridge"],
        "aoi_position_count": board["positions"],
        "aoi_recorded_step_seconds": f"{board['seconds']:g} сек".replace(".", ","),
    }
    details = [
        {"label": LABELS[key], "value": values[key], "delta": delta}
        for key, delta in sorted(contributions.items(), key=lambda pair: -abs(pair[1]))
    ]
    return {
        "baseline": baseline,
        "details": details,
        "raised": [row for row in details if row["delta"] >= 0.00005][:3],
        "lowered": [row for row in details if row["delta"] <= -0.00005][:3],
    }


def inspection_checks(board):
    checks = []
    if board["defects"]:
        checks.append("Откройте замечания первого АОИ и осмотрите указанные позиции по чеклисту изделия.")
    elif board["ng"]:
        checks.append("Посмотрите историю отрицательной попытки АОИ и уточните, почему появился результат NG.")
    if board["feeder"]:
        checks.append(
            f"Сверьте журнал питателей по времени выпуска платы. В истории партии к прогнозу "
            f"зафиксированы ошибки питателей ({board['feeder']}). Уточните, какие позиции они могли затронуть."
        )
    if board["previous_ng"] and board["previous"]:
        checks.append("Посмотрите предыдущие платы этой партии с NG. Сверьте типы замечаний "
                      "и позиции компонентов, чтобы понять, повторяется ли отклонение.")
    elif board["changeover"]:
        checks.append("Сверьте события переналадки с журналом линии и проверьте настройки для этой версии изделия.")
    if not checks:
        checks.append("Для дополнительного осмотра используйте чеклист по этому изделию и его версии.")
    return checks
