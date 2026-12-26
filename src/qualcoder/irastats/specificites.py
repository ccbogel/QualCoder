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

"""Specificities of a partition variable, as in IRaMuTeQ.

For each form and each modality of a partition variable (a code, a case, a
document, a case/file attribute), the chi-square of the 2x2 contingency table
(form present / absent  x  inside the modality / outside) is computed with the
classic formula chi2 = sum((obs - exp)^2 / exp) over the cells, taking the
marginal totals into account (no continuity correction). The signed value is
positive when the form is over-represented in the modality, negative when
under-represented. The two-sided p-value uses the chi2 distribution with
1 degree of freedom (scipy.stats.chi2).

With method="hypergeometric" the p-value is instead the exact probability of
the hypergeometric law (Lafon's specificity model, IRaMuTeQ's default): the
chance of finding at least (over-representation) or at most
(under-representation) the observed count. The signed value is then
sign x -log10(p), so 2 means p = 0.01 and 3 means p = 0.001. It is more
reliable than chi2 for rare forms.
"""

import logging

import numpy as np
from scipy.stats import chi2 as chi2_dist
from scipy.stats import hypergeom

from .errors import AnalysisCancelled
from .lexicon import LexicalTable, counts_by_modality

logger = logging.getLogger(__name__)


def chi2_statistic(a, b, c, d):
    """Classic chi-square of the 2x2 table [[a, b], [c, d]]:
    chi2 = N * (a*d - b*c)^2 / ((a+b)(c+d)(a+c)(b+d)),
    equivalent to sum((obs - exp)^2 / exp) with the marginal totals.
    Degenerate tables give 0.0. The cells can also be arrays, one table per element.
    """

    a, b, c, d = (np.asarray(cell, dtype=float) for cell in (a, b, c, d))
    denominator = (a + b) * (c + d) * (a + c) * (b + d)
    with np.errstate(divide="ignore", invalid="ignore"):
        chi2 = np.where(denominator > 0, (a + b + c + d) * (a * d - b * c) ** 2 / denominator, 0.0)
    return chi2 if chi2.ndim else float(chi2)


def modalities_of(table: LexicalTable, variable: str) -> list:
    """Sorted modalities (non-empty values) of a partition variable. """

    values = [str(v.get(variable, "")) for v in table.segment_variables]
    return sorted({v for v in values if v != ""})


def format_p(p: float) -> str:
    """Format a p-value by convention: 3 decimal places, "<0.001" when smaller. """

    if p < 0.001:
        return "<0.001"
    return f"{p:.3f}"


SPECIFICITY_METHODS = ("chi2", "hypergeometric")


def hypergeometric_p(observed, form_total, part_total, grand_total: int) -> np.ndarray:
    """One-sided hypergeometric probability in the direction of the deviation.
    The counts can be arrays; equal combinations are only calculated once. """

    counts = np.stack([np.ravel(x) for x in np.broadcast_arrays(observed, form_total, part_total)], axis=1)
    unique, inverse = np.unique(counts, axis=0, return_inverse=True)
    observed_, forms_, parts_ = unique.T
    over = observed_ * grand_total >= forms_ * parts_
    p = np.empty(len(unique))
    p[over] = hypergeom.sf(observed_[over] - 1, grand_total, forms_[over], parts_[over])
    p[~over] = hypergeom.cdf(observed_[~over], grand_total, forms_[~over], parts_[~over])
    return p[np.ravel(inverse)].reshape(np.broadcast(observed, form_total, part_total).shape)


def specificity_score(p_value, signe):
    """Signed -log10(p), capped at 300 for p values that underflow to 0. """

    with np.errstate(divide="ignore"):
        return signe * np.minimum(300.0, -np.log10(p_value))


def specificities(table: LexicalTable, variable: str, min_freq: int = 1,
                  p_threshold: float = 0.05, forms: list = None, active_only: bool = True,
                  method: str = "chi2", cancel_check=None) -> list:
    """Specificities of each form for each modality of a variable.

    Args:
        table: a LexicalTable
        variable: partition variable key ("code", "case", "document", "file:<name>",
            "case:<name>")
        min_freq: minimum total frequency of a form to be tested
        p_threshold: keep only rows with p-value <= threshold (None keeps all rows)
        forms: restrict the tested forms to this list
        active_only: test only the active forms of the table (IRaMuTeQ default)
        method: "chi2" or "hypergeometric" (see the module docstring)
        cancel_check: optional callable returning True to abort (AnalysisCancelled)
    Returns:
        List of dicts {forme, modalite, effectif, total_forme, effectif_attendu,
        chi2, signe, valeur, p}, sorted from the most specific to the least
        specific. "signe" is +1 (over-represented), -1 (under-represented) or 0;
        "valeur" is the signed chi2, or the signed -log10(p) with "hypergeometric".
    """

    if method not in SPECIFICITY_METHODS:
        raise ValueError(f"Unknown specificity method: {method}")
    if active_only:
        matrix = table.active_matrix
        form_labels = table.active_forms
    else:
        matrix = table.matrix
        form_labels = table.forms
    modalities, inside = counts_by_modality(matrix, [str(v.get(variable, "")) for v in table.segment_variables])
    form_totals = np.asarray(matrix.sum(axis=1)).ravel()
    grand_total = int(form_totals.sum())
    part_totals = inside.sum(axis=0)
    wanted = set(form_labels if forms is None else forms)
    tested = np.array([i for i, form in enumerate(form_labels)
                       if form_totals[i] >= min_freq and form in wanted], dtype=int)

    results = []
    for start in range(0, len(tested) if modalities else 0, 1000):
        if cancel_check is not None and cancel_check():
            raise AnalysisCancelled()
        rows = tested[start:start + 1000]
        a = inside[rows]                          # form inside each modality
        totals = form_totals[rows][:, None]
        chi2 = chi2_statistic(a, totals - a, part_totals - a, grand_total - totals - part_totals + a)
        signs = np.sign(a * grand_total - totals * part_totals)
        if method == "hypergeometric":
            p_values = hypergeometric_p(a, totals, part_totals, grand_total)
            signed = specificity_score(p_values, signs)
        else:
            p_values = chi2_dist.sf(chi2, df=1)
            signed = signs * chi2
        kept = np.ones(a.shape, dtype=bool) if p_threshold is None else p_values <= p_threshold
        for i, k in np.argwhere(kept):
            results.append({
                "forme": form_labels[rows[i]],
                "modalite": modalities[k],
                "effectif": int(a[i, k]),
                "total_forme": int(totals[i, 0]),
                "effectif_attendu": round(float(totals[i, 0] * part_totals[k] / grand_total), 4),
                "chi2": float(chi2[i, k]),
                "signe": int(signs[i, k]),
                "valeur": float(signed[i, k]),
                "p": float(p_values[i, k]),
            })
    results.sort(key=lambda r: (-abs(r["valeur"] if method == "hypergeometric" else r["chi2"]),
                                r["forme"], r["modalite"]))
    return results


def method_label(method: str) -> str:
    """Visible name of a specificity method. """

    return _("hypergeometric (Lafon)") if method == "hypergeometric" else _("chi-square")


def specificity_rows(results: list) -> list:
    """CSV/HTML rows: [form, modality, count, expected count, chi2, signed value, p].
    The p-value is formatted by convention (3 decimals, "<0.001" when smaller). """

    return [[r["forme"], r["modalite"], r["effectif"], r["effectif_attendu"],
             round(r["chi2"], 6), round(r["valeur"], 6), format_p(r["p"])] for r in results]
