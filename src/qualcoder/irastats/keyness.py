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

Authors: Colin Curtain C, Kai Droege, Justin Missaghieh--Poncet, Lorenzo Salomao
https://github.com/ccbogel/QualCoder
https://qualcoder.wordpress.com/
https://qualcoder.org/
"""

"""Keyness (characteristic forms) of the modalities of a partition variable,
as in rainette's rainette_stats / quanteda's textstat_keyness.

For each form and each modality (group) of the variable, the 2x2 contingency
table (form present x inside the group) is summarised by one of four measures:

- "chi2": Pearson chi-square (no continuity correction), with two-sided p-value
  (chi2 distribution, df = 1)
- "lr": log-likelihood ratio G^2, with two-sided p-value (chi2 distribution,
  df = 1)
- "frequency": raw count of the form in the group (no p-value)
- "docprop": difference of document proportions (share of segments of the
  group containing the form minus the share outside), no p-value

The sign is +1 when the form is over-represented in the group, -1 when
under-represented. reinert_keyness applies the same computation to the
classes of a Reinert classification (the "classe" variable).
"""

import logging
import math

import numpy as np
from scipy.stats import chi2 as chi2_dist

from .errors import AnalysisCancelled
from .lexicon import LexicalTable
from .specificites import chi2_statistic, format_p

logger = logging.getLogger(__name__)

MEASURES = ("chi2", "lr", "frequency", "docprop")


def lr_statistic(a: int, b: int, c: int, d: int) -> float:
    """Log-likelihood ratio G^2 of the 2x2 table [[a, b], [c, d]]:
    2 * sum over cells of O * ln(O / E) with the marginal totals as expected
    values. Returns 0.0 for degenerate tables. """

    n = a + b + c + d
    if n == 0:
        return 0.0
    row1, row2 = a + b, c + d
    col1, col2 = a + c, b + d
    total = 0.0
    for obs, row, col in ((a, row1, col1), (b, row1, col2), (c, row2, col1), (d, row2, col2)):
        if obs <= 0 or row == 0 or col == 0:
            continue
        expected = row * col / n
        total += obs * math.log(obs / expected)
    return 2.0 * total


def _keyness_core(matrix, form_labels: list, values: list, variable: str, measure: str,
                   n_terms: int, show_negative: bool, max_p, min_freq: int,
                   forms: list, cancel_check=None) -> dict:
    """Keyness of each form for each modality of `values` (one label per column
    of `matrix`, a sparse forms x segments matrix). """

    if measure not in MEASURES:
        raise ValueError(f"Unknown measure: {measure}")
    col_totals = np.asarray(matrix.sum(axis=0)).ravel()
    grand_total = int(col_totals.sum())
    modalities = sorted({v for v in values if v != ""})
    groups = []
    for modality in modalities:
        if cancel_check is not None and cancel_check():
            raise AnalysisCancelled()
        mask = np.array([value == modality for value in values], dtype=bool)
        n_in = int(mask.sum())
        col_in = int(col_totals[mask].sum())
        rows = []
        for row, form in enumerate(form_labels):
            counts = np.asarray(matrix[row].todense()).ravel()
            total_form = int(counts.sum())
            if total_form < min_freq:
                continue
            if forms is not None and form not in forms:
                continue
            a = int(counts[mask].sum())          # form inside the group
            b = total_form - a                    # form outside
            c = col_in - a                         # other forms inside
            d = grand_total - a - b - c            # other forms outside
            expected_a = (a + b) * (a + c) / grand_total if grand_total else 0.0
            if a > expected_a:
                signe = 1
            elif a < expected_a:
                signe = -1
            else:
                signe = 0
            if measure == "chi2":
                valeur = chi2_statistic(a, b, c, d)
                p_value = float(chi2_dist.sf(valeur, df=1))
            elif measure == "lr":
                valeur = lr_statistic(a, b, c, d)
                p_value = float(chi2_dist.sf(valeur, df=1))
            elif measure == "frequency":
                valeur = float(a)
                p_value = None
            else:  # docprop
                doc_in = int((counts[mask] > 0).sum())
                doc_out = int((counts[~mask] > 0).sum())
                n_out = int((~mask).sum())
                p_in = (doc_in / n_in) if n_in else 0.0
                p_out = (doc_out / n_out) if n_out else 0.0
                valeur = p_in - p_out
                p_value = None
                signe = 1 if valeur > 0 else (-1 if valeur < 0 else 0)
            if p_value is not None and max_p is not None and p_value > max_p:
                continue
            rows.append({"forme": form, "frequence": total_form, "valeur": valeur,
                         "signe": signe, "p": p_value})
        positives = sorted((r for r in rows if r["signe"] > 0), key=lambda r: -r["valeur"])[:n_terms]
        negatives = []
        if show_negative:
            negatives = sorted((r for r in rows if r["signe"] < 0), key=lambda r: r["valeur"])[:n_terms]
        groups.append({"modalite": modality, "n_segments": n_in, "rows": positives + negatives})
    return {"variable": variable, "measure": measure, "groups": groups}


def keyness(table: LexicalTable, variable: str, measure: str = "chi2", n_terms: int = 15,
            show_negative: bool = True, max_p: float = 0.05, min_freq: int = 1,
            forms: list = None, active_only: bool = True, cancel_check=None) -> dict:
    """Keyness of the forms for each modality of a partition variable of the
    lexical table (code, case, document, file/case attribute).

    Args:
        table: a LexicalTable
        variable: partition variable key
        measure: one of MEASURES ("chi2", "lr", "frequency", "docprop")
        n_terms: number of forms kept per side (over-/under-represented)
        show_negative: also keep the under-represented forms
        max_p: drop rows with a p-value above this threshold (chi2/lr only;
            None keeps everything)
        min_freq: minimum total frequency of a form to be tested
        forms: restrict the tested forms to this list
        active_only: test only the active forms of the table
        cancel_check: optional callable returning True to abort (AnalysisCancelled)
    Returns:
        {"variable", "measure", "groups": [{"modalite", "n_segments", "rows":
        [{"forme", "frequence", "valeur", "signe", "p"}]}]}
    """

    if active_only:
        matrix = table.active_matrix
        form_labels = table.active_forms
    else:
        matrix = table.matrix
        form_labels = table.forms
    values = [str(v.get(variable, "")) for v in table.segment_variables]
    return _keyness_core(matrix, form_labels, values, variable, measure, n_terms,
                          show_negative, max_p, min_freq, forms, cancel_check=cancel_check)


def reinert_keyness(uci_table: LexicalTable, reinert_result: dict, measure: str = "chi2",
                   n_terms: int = 15, show_negative: bool = True, max_p: float = 0.05,
                   min_freq: int = 1, cancel_check=None) -> dict:
    """Keyness of the forms of each class of a Reinert classification
    (rainette_stats on the CHD classes): the "classe" variable is built from
    the class_of_uci labels of the classification result.

    Args:
        uci_table: LexicalTable whose columns are the UCI (built with
            build_lexical_table(build_uci_segments(...)))
        reinert_result: result of reinert_classification on uci_table
        measure, n_terms, show_negative, max_p, min_freq, cancel_check: as in keyness()
    Returns:
        Same structure as keyness(), with variable "classe" and modalities
        "classe 1", "classe 2", ...
    """

    class_of_uci = reinert_result["class_of_uci"]
    if len(class_of_uci) != uci_table.matrix.shape[1]:
        raise ValueError("reinert_result does not match the UCI table (class_of_uci length)")
    values = [f"classe {c}" for c in class_of_uci]
    return _keyness_core(uci_table.active_matrix, list(uci_table.active_forms), values, "classe",
                          measure, n_terms, show_negative, max_p, min_freq, None,
                          cancel_check=cancel_check)


def keyness_rows(result: dict) -> list:
    """CSV/HTML rows: [modality, form, frequency, value, sign, p] for every group;
    the p-value is formatted by convention when present. """

    rows = []
    for group in result["groups"]:
        for row in group["rows"]:
            rows.append([group["modalite"], row["forme"], row["frequence"],
                         round(row["valeur"], 6), row["signe"],
                         format_p(row["p"]) if row["p"] is not None else ""])
    return rows
