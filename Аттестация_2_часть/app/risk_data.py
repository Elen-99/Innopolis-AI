import csv
from collections import defaultdict
from datetime import datetime
from functools import lru_cache

from risk_explanation import load_explanations

SIGNAL_MIN_BOARDS = 10
SIGNAL_MIN_MARKED = 3
SIGNAL_SHARE = 20


def rows(directory, name):
    with (directory / name).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


@lru_cache(maxsize=2)
def load(directory):
    features = {row["board_id"]: row for row in rows(directory, "features.csv")}
    boards = []
    for row in rows(directory, "forecast.csv"):
        detail = features[row["board_id"]]
        for field in ("serial_number", "batch_number", "prediction_timestamp"):
            if row[field] != detail[field]:
                raise ValueError(f"Несовпадение поля {field} в выгрузках")
        boards.append({
            "serial": row["serial_number"],
            "batch": row["batch_number"],
            "product": detail["product_code"],
            "version": detail["product_version"],
            "first_version": detail["is_first_batch_for_version"] == "t",
            "average_minutes": float(detail["avg_op_duration_min"]),
            "stamp": datetime.fromisoformat(row["prediction_timestamp"]),
            "risk": float(row["risk_score"]),
            "rank": int(row["priority_rank"]),
            "marked": row["extra_check"] == "True",
            "ng": detail["first_aoi_had_ng"] == "t",
            "defects": int(detail["first_aoi_defect_count"]),
            "missing": int(detail["aoi_missing_count"]),
            "shift": int(detail["aoi_shift_count"]),
            "bridge": int(detail["aoi_bridge_count"]),
            "solder": int(detail["solder_defect_count"]),
            "positions": int(detail["aoi_position_count"]),
            "seconds": float(detail["aoi_recorded_step_seconds"]),
            "feeder": int(detail["batch_feeder_errors_before_pred"]),
            "changeover": detail["recent_changeover_flag"] == "1",
            "previous": int(detail["prior_boards_in_batch"]),
            "previous_ng": float(detail["prior_board_ng_rate"]),
        })

    boards.sort(key=lambda board: board["rank"])
    by_serial = {board["serial"]: board for board in boards}
    if not boards or len(boards) != len(by_serial):
        raise ValueError("Прогноз пуст или содержит повторяющиеся платы")

    models = sorted(rows(directory, "comparison.csv"), key=lambda row: float(row["AP"]), reverse=True)
    comparison = defaultdict(dict)
    for row in rows(directory, "rule_comparison.csv"):
        comparison[int(row["Доля проверки, %"])][row["Способ"]] = {
            "checked": int(row["Плат в очереди"]),
            "found": int(row["Получили наряд позднее"]),
            "precision": float(row["Доля в очереди"]),
            "recall": float(row["Доля всех нарядов"]),
        }
    for share in (5, 10, 20):
        if len(comparison[share]) != 4:
            raise ValueError("Выгрузка сравнения моделей неполная")
    return {
        "boards": boards,
        "by_serial": by_serial,
        "batches": sorted({b["batch"] for b in boards}),
        "products": sorted({b["product"] for b in boards}),
        "comparison": comparison,
        "models": models,
        "marked_count": sum(board["marked"] for board in boards),
        "explanations": load_explanations(directory),
        "first": min(b["stamp"].date() for b in boards),
        "last": max(b["stamp"].date() for b in boards),
    }


def signal_batches(boards, reviews):
    groups = defaultdict(list)
    for board in boards:
        groups[board["batch"]].append(board)

    signals = []
    for batch, group in groups.items():
        total = len(group)
        marked = [board for board in group if board["marked"]]
        if total < SIGNAL_MIN_BOARDS or len(marked) < SIGNAL_MIN_MARKED:
            continue
        if 100 * len(marked) < SIGNAL_SHARE * total:
            continue
        reviewed = sum(reviews.get(board["serial"], {}).get("status") == "reviewed" for board in marked)
        signals.append({
            "batch": batch,
            "total": total,
            "marked": len(marked),
            "open": len(marked) - reviewed,
            "reviewed": reviewed,
            "share": len(marked) / total,
            "product": marked[0]["product"],
        })
    return sorted(signals, key=lambda group: (-group["open"], -group["marked"], group["batch"]))
