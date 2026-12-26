# -*- coding: utf-8 -*-

"""
This file is part of QualCoder.

QualCoder is free software: you can redistribute it and/or modify it under the
terms of the GNU Lesser General Public License as published by the Free Software
Foundation, either version 3 of the License, or (at your option) any later version.

QualCoder is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
See the GNU General Public License for more details.

You should have received a copy of the GNU Lesser General Public License along with QualCoder.
If not, see <https://www.gnu.org/licenses/>.

Authors: Colin Curtain C, Kai Droege, Justin Missaghieh--Poncet, Lorenzo Salomón
https://github.com/ccbogel/QualCoder
https://qualcoder.wordpress.com/
https://qualcoder.org/
"""

"""Crosstabs (tableaux croisés) of the partition variables of the corpus, as in
the matrix analyses of IRaMuTeQ (tabchi2, tabchi2mcnemar, tabfrequence).

A segment (text unit) is counted in the cell of its two variable modalities.
The chi-square test of independence is the classic Pearson chi2 (no continuity
correction by default, as in IRaMuTeQ); the McNemar test applies to a paired 2x2
table (e.g. the same question asked at two times), so both variables must have
the same two categories.
"""

import logging

import numpy as np
from scipy.stats import chi2 as chi2_dist
from scipy.stats import chi2_contingency

from .specificites import format_p

logger = logging.getLogger(__name__)


def _values(segments: list, variable: str) -> list:
    """Modality of each segment for a variable ("" when absent). """

    return [str(segment.get("variables", {}).get(variable, "")) for segment in segments]


def frequency_table(segments: list, variable: str) -> list:
    """Frequency table of a partition variable: one dict per non-empty modality.

    Returns:
        List of {modalite, effectif, pourcentage}, sorted by decreasing count
        then alphabetically. Segments without a value for the variable are
        counted in the "" modality only if include_empty is requested by the
        caller through the returned total; here empty values are skipped.
    """

    values = [v for v in _values(segments, variable) if v != ""]
    total = len(values)
    counts = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    table = [{"modalite": mod, "effectif": count,
              "pourcentage": round(100.0 * count / total, 2) if total else 0.0}
             for mod, count in counts.items()]
    table.sort(key=lambda row: (-row["effectif"], row["modalite"]))
    return table


def frequency_table_rows(table: list) -> list:
    """CSV/HTML rows of a frequency table: [modalite, effectif, pourcentage]. """

    return [[row["modalite"], row["effectif"], row["pourcentage"]] for row in table]


def contingency_table(segments: list, row_variable: str, col_variable: str) -> tuple:
    """Contingency table (modalities x modalities) of segment counts.

    Returns:
        (row_labels, col_labels, matrix) with matrix a dense int array; rows
        and columns are the sorted non-empty modalities.
    """

    row_values = _values(segments, row_variable)
    col_values = _values(segments, col_variable)
    row_labels = sorted({v for v in row_values if v != ""})
    col_labels = sorted({v for v in col_values if v != ""})
    row_index = {label: i for i, label in enumerate(row_labels)}
    col_index = {label: j for j, label in enumerate(col_labels)}
    matrix = np.zeros((len(row_labels), len(col_labels)), dtype=np.int64)
    for rv, cv in zip(row_values, col_values):
        if rv and cv:
            matrix[row_index[rv], col_index[cv]] += 1
    return row_labels, col_labels, matrix


def chi2_test(matrix, correction: bool = False) -> dict:
    """Chi-square test of independence of a contingency table of counts.

    Args:
        matrix: 2D array-like of counts
        correction: apply Yates continuity correction (2x2 tables only);
            False by default, as in IRaMuTeQ
    Returns:
        {chi2, df, p, n, cramers_v}; degenerate tables give chi2=0, df=0, p=1.
    """

    M = np.asarray(matrix, dtype=float)
    n = M.sum()
    if M.size == 0 or n == 0:
        return {"chi2": 0.0, "df": 0, "p": 1.0, "n": int(n), "cramers_v": 0.0}
    # drop rows/columns with a zero total: scipy raises on the zero expected
    # frequencies they produce (a modality can be empty in the other variable)
    keep_rows = M.sum(axis=1) > 0
    keep_cols = M.sum(axis=0) > 0
    M = M[np.ix_(keep_rows, keep_cols)]
    if M.shape[0] < 2 or M.shape[1] < 2:
        return {"chi2": 0.0, "df": 0, "p": 1.0, "n": int(n), "cramers_v": 0.0}
    result = chi2_contingency(M, correction=correction)
    chi2_value, p_value, df, _ = result
    k = min(M.shape[0], M.shape[1]) - 1
    cramers_v = float(np.sqrt(chi2_value / (n * k))) if k > 0 and n > 0 else 0.0
    return {"chi2": float(chi2_value), "df": int(df), "p": float(p_value),
            "n": int(n), "cramers_v": cramers_v}


def mcnemar_test(matrix, correction: bool = True) -> dict:
    """McNemar test on a paired 2x2 table [[a, b], [c, d]] (b, c = discordant pairs).

    Args:
        matrix: 2x2 array-like
        correction: apply the continuity correction (|b-c|-1)^2/(b+c)
    Returns:
        {a, b, c, d, chi2, p, n_pairs}; b+c = 0 gives chi2=0, p=1.
    """

    M = np.asarray(matrix, dtype=float)
    if M.shape != (2, 2):
        raise ValueError("McNemar test requires a 2x2 table")
    a, b, c, d = (int(M[i, j]) for i in range(2) for j in range(2))
    discordant = b + c
    if discordant == 0:
        chi2_value = 0.0
    elif correction:
        chi2_value = (abs(b - c) - 1) ** 2 / discordant
    else:
        chi2_value = (b - c) ** 2 / discordant
    p_value = float(chi2_dist.sf(chi2_value, df=1))
    return {"a": a, "b": b, "c": c, "d": d, "chi2": float(chi2_value), "p": p_value,
            "n_pairs": discordant}


def is_paired_2x2(result: dict) -> bool:
    """True when the two variables of a crosstab have the same two categories. """

    return len(result["row_labels"]) == 2 and result["row_labels"] == result["col_labels"]


def crosstab(segments: list, row_variable: str, col_variable: str, correction: bool = False) -> dict:
    """Full crosstab of two partition variables: counts, totals, percentages and
    the chi-square test of independence.

    Returns:
        dict with row_labels, col_labels, matrix, row_totals, col_totals, total,
        cell_percent (percent of the total per cell), row_percent (percent within
        each row), col_percent (percent within each column) and "chi2" (the
        chi2_test result).
    """

    row_labels, col_labels, matrix = contingency_table(segments, row_variable, col_variable)
    row_totals = matrix.sum(axis=1)
    col_totals = matrix.sum(axis=0)
    total = int(matrix.sum())
    cell_percent = np.zeros_like(matrix, dtype=float)
    row_percent = np.zeros_like(matrix, dtype=float)
    col_percent = np.zeros_like(matrix, dtype=float)
    if total:
        cell_percent = matrix / total * 100
        row_percent = matrix / np.where(row_totals == 0, 1, row_totals)[:, None] * 100
        col_percent = matrix / np.where(col_totals == 0, 1, col_totals)[None, :] * 100
    return {
        "row_labels": row_labels,
        "col_labels": col_labels,
        "matrix": matrix,
        "row_totals": row_totals,
        "col_totals": col_totals,
        "total": total,
        "cell_percent": cell_percent,
        "row_percent": row_percent,
        "col_percent": col_percent,
        "chi2": chi2_test(matrix, correction=correction),
    }


def crosstab_rows(result: dict) -> list:
    """CSV/HTML rows of a crosstab: one row per row modality with the counts per
    column modality, the row total and the chi2 summary in the header rows.

    Layout: ["", col1, col2, ..., "total"], then one row per row modality,
    then a "total" row, then ["chi2", value], ["df", value], ["p", value],
    ["n", value], ["Cramer's V", value].
    """

    rows = [[""] + list(result["col_labels"]) + [_("total")]]
    for i, label in enumerate(result["row_labels"]):
        rows.append([label] + [int(v) for v in result["matrix"][i]] + [int(result["row_totals"][i])])
    rows.append([_("total")] + [int(v) for v in result["col_totals"]] + [result["total"]])
    chi2 = result["chi2"]
    rows.append(["chi2", round(chi2["chi2"], 6)])
    rows.append(["df", chi2["df"]])
    rows.append(["p", format_p(chi2["p"])])
    rows.append(["n", chi2["n"]])
    rows.append([_("Cramer's V"), round(chi2["cramers_v"], 6)])
    return rows
