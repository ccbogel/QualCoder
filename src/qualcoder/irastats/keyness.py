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

import numpy as np
from scipy.stats import chi2 as chi2_dist

from .errors import AnalysisCancelled
from .lexicon import LexicalTable, counts_by_modality
from .specificites import chi2_statistic, format_p

logger = logging.getLogger(__name__)

MEASURES = ("chi2", "lr", "frequency", "docprop")


def lr_statistic(a, b, c, d):
    """Log-likelihood ratio G^2 of the 2x2 table [[a, b], [c, d]]:
    2 * sum over cells of O * ln(O / E) with the marginal totals as expected
    values. Degenerate tables give 0.0. The cells can also be arrays, one table
    per element. """

    a, b, c, d = (np.asarray(cell, dtype=float) for cell in (a, b, c, d))
    n = a + b + c + d
    total = np.zeros(n.shape)
    with np.errstate(divide="ignore", invalid="ignore"):
        for observed, row, col in ((a, a + b, a + c), (b, a + b, b + d), (c, c + d, a + c), (d, c + d, b + d)):
            total = total + np.where(observed > 0, observed * np.log(observed * n / (row * col)), 0.0)
    return 2.0 * total if total.ndim else 2.0 * float(total)


def _keyness_core(matrix, form_labels: list, values: list, variable: str, measure: str,
                  n_terms: int, show_negative: bool, max_p, min_freq: int,
                  forms: list, cancel_check=None) -> dict:
    """Keyness of each form for each modality of `values` (one label per column
    of `matrix`, a sparse forms x segments matrix). """

    if measure not in MEASURES:
        raise ValueError(f"Unknown measure: {measure}")
    modalities, inside = counts_by_modality(matrix, values)
    _modalities, segments_inside = counts_by_modality((matrix > 0).astype(np.int64), values)
    form_totals = np.asarray(matrix.sum(axis=1)).ravel()
    segment_totals = np.asarray((matrix > 0).sum(axis=1)).ravel()
    grand_total = int(form_totals.sum())
    wanted = set(form_labels if forms is None else forms)
    tested = np.array([i for i, form in enumerate(form_labels)
                       if form_totals[i] >= min_freq and form in wanted], dtype=int)
    groups = []
    for k, modality in enumerate(modalities):
        if cancel_check is not None and cancel_check():
            raise AnalysisCancelled()
        n_in = values.count(modality)
        a = inside[tested, k]                     # form inside the group
        b = form_totals[tested] - a               # form outside
        c = inside[:, k].sum() - a                # other forms inside
        d = grand_total - a - b - c               # other forms outside
        expected = (a + b) * (a + c) / max(grand_total, 1)
        signs = np.sign(a * grand_total - (a + b) * (a + c))
        p_values = None
        if measure in ("chi2", "lr"):
            strength = chi2_statistic(a, b, c, d) if measure == "chi2" else lr_statistic(a, b, c, d)
            p_values = chi2_dist.sf(strength, df=1)
            result = strength
        elif measure == "frequency":
            result = a.astype(float)
            strength = np.where(signs < 0, expected - a, result)  # largest deficit first
        else:  # docprop
            n_out = len(values) - n_in
            segments_in = segments_inside[tested, k]
            result = segments_in / max(n_in, 1) - (segment_totals[tested] - segments_in) / max(n_out, 1)
            signs = np.sign(result)
            strength = np.abs(result)
        kept = np.ones(len(tested), dtype=bool)
        if p_values is not None and max_p is not None:
            kept = p_values <= max_p
        rows = []
        for sign in (1, -1) if show_negative else (1,):
            # the most over-represented forms, then the most under-represented ones
            selected = np.where(kept & (signs == sign))[0]
            for i in selected[np.argsort(-strength[selected], kind="stable")][:n_terms]:
                rows.append({"forme": form_labels[tested[i]], "frequence": int(form_totals[tested[i]]),
                             "valeur": float(result[i]), "signe": sign,
                             "p": float(p_values[i]) if p_values is not None else None})
        groups.append({"modalite": modality, "n_segments": n_in, "rows": rows})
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
        uci_table: LexicalTable whose columns are the UCI (the "table" of the
            classification result)
        reinert_result: result of reinert_classification on uci_table
        measure, n_terms, show_negative, max_p, min_freq, cancel_check: as in keyness()
    Returns:
        Same structure as keyness(), with variable "classe" and one modality per
        class. The unclassified UCI are left out.
    """

    class_of_uci = reinert_result["class_of_uci"]
    if len(class_of_uci) != uci_table.matrix.shape[1]:
        raise ValueError("reinert_result does not match the UCI table (class_of_uci length)")
    classified = [i for i, class_id in enumerate(class_of_uci) if class_id > 0]
    # padded, so that class 10 comes after class 9
    values = [f"{class_of_uci[i]:06d}" for i in classified]
    result = _keyness_core(uci_table.active_matrix[:, classified], list(uci_table.active_forms), values, "classe",
                           measure, n_terms, show_negative, max_p, min_freq, None, cancel_check=cancel_check)
    for group in result["groups"]:
        group["modalite"] = _("Class") + f" {int(group['modalite'])}"
    return result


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
