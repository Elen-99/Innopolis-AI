"""Export local path contributions for an already trained forecast pipeline."""

import json


def export_explanations(model, inputs, serials, output):
    import numpy as np

    prepare = model["prepare"]
    forest = model["classify"]
    transformed = prepare.transform(inputs)
    fields = list(inputs.columns)
    serials = list(serials)
    if len(serials) != len(inputs) or len(set(serials)) != len(inputs):
        raise ValueError("Для объяснений нужны уникальные платы в порядке прогноза")

    source_columns = []
    for name in prepare.get_feature_names_out():
        group, column = name.split("__", maxsplit=1)
        if group == "category":
            column = next(c for c in fields if column.startswith(c + "_"))
        else:
            column = column.removeprefix("missingindicator_")
        source_columns.append(fields.index(column))

    feature_indices = np.asarray(source_columns)
    contributions = np.zeros((len(inputs), len(fields)))
    baseline = 0.0
    for estimator in forest.estimators_:
        tree = estimator.tree_
        counts = tree.value[:, 0, :]
        probability = counts[:, 1] / counts.sum(axis=1)
        baseline += probability[0]

        parents = np.zeros(tree.node_count, dtype=int)
        split_nodes = np.flatnonzero(tree.children_left != tree.children_right)
        parents[tree.children_left[split_nodes]] = split_nodes
        parents[tree.children_right[split_nodes]] = split_nodes
        path = estimator.decision_path(transformed)
        has_parent = path.indices != 0
        nodes = path.indices[has_parent]
        parent = parents[nodes]
        samples = np.repeat(np.arange(len(inputs)), np.diff(path.indptr))[has_parent]
        np.add.at(
            contributions,
            (samples, feature_indices[tree.feature[parent]]),
            probability[nodes] - probability[parent],
        )

    baseline /= len(forest.estimators_)
    contributions /= len(forest.estimators_)
    scores = model.predict_proba(inputs)[:, 1]
    if not np.allclose(baseline + contributions.sum(axis=1), scores, rtol=0, atol=1e-10):
        raise ValueError("Вклады по деревьям не восстанавливают прогноз")
    export = {
        "baseline": round(float(baseline), 10),
        "features": fields,
        "boards": dict(zip(serials, np.round(contributions, 10).tolist(), strict=True)),
    }
    output.write_text(json.dumps(export, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    return scores
