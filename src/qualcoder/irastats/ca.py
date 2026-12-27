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

"""Correspondence analysis (AFC) of a lexical table, by SVD of the standardized
residuals (no prince). Typical use: forms x modalities of a partition variable,
or forms x segments.
"""

import logging

import numpy as np
from matplotlib.figure import Figure
from scipy import sparse
from scipy.sparse.linalg import LinearOperator, lobpcg

from .errors import AnalysisCancelled
from .lexicon import LexicalTable, counts_by_modality

logger = logging.getLogger(__name__)


def lexical_table_by_variable(table: LexicalTable, variable: str, active_only: bool = True):
    """Aggregate the lexical table into a forms x modalities contingency matrix.

    Args:
        table: a LexicalTable
        variable: partition variable key ("code", "case", "document", ...)
        active_only: keep only the active forms as rows
    Returns:
        (row_labels, col_labels, matrix) with matrix a sparse csr of counts.
        Segments without a value for the variable are left out.
    """

    matrix = table.active_matrix if active_only else table.matrix
    row_labels = list(table.active_forms) if active_only else list(table.forms)
    col_labels, counts = counts_by_modality(matrix, [str(v.get(variable, "")) for v in table.segment_variables])
    return row_labels, col_labels, sparse.csr_matrix(counts)


def _first_axes(scaled, root_r: np.ndarray, root_c: np.ndarray, n_axes: int):
    """First singular vectors of scaled - outer(root_r, root_c), without
    calculating the others. Returns (U, singular values, Vt), as the full SVD, or
    None when they are not exact (e.g. most segments are repeated). """

    if scaled.shape[0] < scaled.shape[1]:
        axes = _first_axes(scaled.T.tocsr(), root_c, root_r, n_axes)
        return axes and (axes[2].T, axes[1], axes[0].T)
    n = scaled.shape[1]
    crossed = LinearOperator(
        (n, n), dtype=float, matvec=lambda x: scaled.T @ (scaled @ x) - root_c * (root_c @ x),
        matmat=lambda x: scaled.T @ (scaled @ x) - np.outer(root_c, root_c @ x))
    eigenvalues, V = lobpcg(crossed, np.random.default_rng(0).normal(size=(n, n_axes)), tol=1e-8, maxiter=500)
    if np.linalg.norm(crossed @ V - V * eigenvalues, axis=0).max() > 1e-6:
        return None
    order = np.argsort(-eigenvalues)
    s = np.sqrt(np.maximum(eigenvalues[order], 1e-12))
    V = V[:, order]
    return (scaled @ V - np.outer(root_r, root_c @ V)) / s, s, V.T


def correspondence_analysis(matrix, row_labels: list = None, col_labels: list = None, n_axes: int = None) -> dict:
    """Correspondence analysis of a contingency matrix of counts, by SVD.

    Args:
        matrix: 2D array-like of counts (scipy sparse or numpy)
        row_labels, col_labels: optional labels
        n_axes: calculate only the first axes (None = all), for large matrices
    Returns:
        dict with: eigenvalues, inertia, percent (percent of inertia per axis),
        cumulative, row_coords / col_coords (principal coordinates),
        row_masses / col_masses, row_freq / col_freq, row_contrib / col_contrib
        (contribution to each axis), row_cos2 / col_cos2 (squared cosines),
        row_labels, col_labels. Rows/columns with zero total are dropped, and so
        are the axes without inertia (at least one axis is returned).
    """

    M = sparse.csr_matrix(matrix, dtype=float)
    row_keep = np.asarray(M.sum(axis=1)).ravel() > 0
    col_keep = np.asarray(M.sum(axis=0)).ravel() > 0
    M = M[row_keep][:, col_keep]
    if row_labels is not None:
        row_labels = [label for label, keep in zip(row_labels, row_keep) if keep]
    if col_labels is not None:
        col_labels = [label for label, keep in zip(col_labels, col_keep) if keep]
    if min(M.shape) == 0 or M.sum() == 0:
        raise ValueError(_("There is no text to analyse."))

    P = M / M.sum()
    r = np.asarray(P.sum(axis=1)).ravel()
    c = np.asarray(P.sum(axis=0)).ravel()
    root_r, root_c = np.sqrt(r), np.sqrt(c)
    # standardized residuals: scaled - outer(root_r, root_c)
    scaled = (sparse.diags(1 / root_r) @ P @ sparse.diags(1 / root_c)).tocsr()
    large = n_axes is not None and min(M.shape) > max(10 * n_axes, 200)
    axes = _first_axes(scaled, root_r, root_c, n_axes) if large else None
    U, s, Vt = axes or np.linalg.svd(scaled.toarray() - np.outer(root_r, root_c), full_matrices=False)
    U, s, Vt = U[:, :n_axes], s[:n_axes], Vt[:n_axes]
    # squared distance of each point to the centre, over all the axes
    squared = scaled.multiply(scaled)
    row_dist2 = np.asarray(squared.sum(axis=1)).ravel() / r - 1
    col_dist2 = np.asarray(squared.sum(axis=0)).ravel() / c - 1
    inertia = max(float(squared.sum()) - 1, 0.0)
    with_inertia = max(int((s ** 2 > 1e-12).sum()), 1)
    U, s, Vt = U[:, :with_inertia], s[:with_inertia], Vt[:with_inertia]
    eigenvalues = s ** 2
    F = U * s / root_r[:, None]          # row principal coordinates
    G = Vt.T * s / root_c[:, None]       # column principal coordinates
    row_contrib, col_contrib = (
        np.divide(mass[:, None] * coords ** 2, eigenvalues, out=np.zeros_like(coords), where=eigenvalues > 1e-12)
        for mass, coords in ((r, F), (c, G)))
    row_cos2, col_cos2 = (
        np.divide(coords ** 2, dist2[:, None], out=np.zeros_like(coords), where=dist2[:, None] > 1e-12)
        for coords, dist2 in ((F, row_dist2), (G, col_dist2)))
    percent = eigenvalues / inertia * 100 if inertia > 1e-12 else np.zeros(len(eigenvalues))
    return {
        "eigenvalues": eigenvalues,
        "inertia": inertia,
        "percent": percent,
        "cumulative": np.cumsum(percent),
        "row_coords": F,
        "col_coords": G,
        "row_masses": r,
        "col_masses": c,
        "row_freq": np.asarray(M.sum(axis=1)).ravel(),
        "col_freq": np.asarray(M.sum(axis=0)).ravel(),
        "row_contrib": row_contrib,
        "col_contrib": col_contrib,
        "row_cos2": row_cos2,
        "col_cos2": col_cos2,
        "row_labels": row_labels if row_labels is not None else [str(i) for i in range(M.shape[0])],
        "col_labels": col_labels if col_labels is not None else [str(j) for j in range(M.shape[1])],
    }


def chart_label(text, length: int = None) -> str:
    """Text for a chart, cut to a length. matplotlib would read "$5 to $10" as a formula. """

    return str(text)[:length].replace("$", r"\$")


def _spread_heights(x: np.ndarray, levels: int = 12) -> np.ndarray:
    """Heights that keep the labels of a single-axis map apart: neighbours on the
    axis go to different lines, above and below it. """

    heights = np.empty(len(x))
    for rank, point in enumerate(np.argsort(x, kind="stable")):
        level = rank % (2 * levels)
        heights[point] = (level // 2 + 1) * (1 if level % 2 else -1)
    return heights


def _annotate_points(ax, points: np.ndarray, labels: list, offset: float, **text_options):
    """Label the points beside their marker. Points that fall on the same place
    (e.g. the forms of a single modality) share one label, one name per line. """

    spread = np.ptp(points, axis=0)
    places = {}
    for point, label in zip(points, labels):
        place = tuple(np.round(40 * point / np.where(spread > 0, spread, 1)))
        places.setdefault(place, []).append((point, label))
    for members in places.values():
        names = [label for _point, label in members[:6]] + (["..."] if len(members) > 6 else [])
        ax.annotate("\n".join(names), members[0][0], xytext=(offset, 0), textcoords="offset points",
                    ha="left", va="center", zorder=4, **text_options)


def _finish_factor_map(ax, result: dict, i: int, j: int, title: str):
    """Axes, legend and title shared by the factor maps. """

    ax.axhline(0, color="#cccccc", linewidth=0.8)
    ax.axvline(0, color="#cccccc", linewidth=0.8)
    ax.set_xlabel(_("Axis") + f" {i + 1} ({result['percent'][i]:.1f}%)")
    if i == j:
        ax.set_yticks([])
        ax.set_ylabel(_("There is only one axis: the height has no meaning"))
    else:
        ax.set_ylabel(_("Axis") + f" {j + 1} ({result['percent'][j]:.1f}%)")
    ax.set_title(title)
    ax.margins(0.1)
    ax.legend(loc="best")


def plot_ca(result: dict, axes=(0, 1), top_forms: int = 40, figsize=(10, 8)) -> Figure:
    """Factor map of a correspondence analysis: row points (forms, blue) sized by
    frequency and column points (modalities, red); the forms with the highest
    contribution to the two displayed axes are annotated. With a single axis (two
    modalities) the height only keeps the labels apart. """

    from ..cjk_fonts import matplotlib_cjk_font_context
    with matplotlib_cjk_font_context():
        fig = Figure(figsize=figsize)
        ax = fig.add_subplot(111)
        # clamp the requested axes to the available ones
        n_axes = result["row_coords"].shape[1]
        i = min(axes[0], n_axes - 1)
        j = min(axes[1], n_axes - 1)
        contrib = result["row_contrib"][:, i] + (result["row_contrib"][:, j] if i != j else 0)
        annotated = np.argsort(-contrib, kind="stable")[:top_forms]
        F = result["row_coords"][:, [i, j]].copy()
        G = result["col_coords"][:, [i, j]].copy()
        if i == j:
            F[:, 1] = 0
            F[annotated, 1] = _spread_heights(F[annotated, 0])
            G[:, 1] = 0
        row_freq = result["row_freq"]
        sizes = 20 + 8 * row_freq / max(row_freq.max(), 1) * 10
        ax.scatter(F[:, 0], F[:, 1], s=sizes, c="#22a7f0", edgecolors="#115f9a", linewidths=0.8,
                   label=_("forms"), zorder=3)
        ax.scatter(G[:, 0], G[:, 1], s=120, c="#e14b31", marker="s", label=_("modalities"), zorder=3)
        _annotate_points(ax, F[annotated], [chart_label(result["row_labels"][k], 30) for k in annotated], 5,
                         fontsize=7)
        _annotate_points(ax, G, [chart_label(label, 30) for label in result["col_labels"]], 8, fontsize=9,
                         color="#e14b31", bbox={"facecolor": "white", "edgecolor": "none", "alpha": 0.85, "pad": 1})
        _finish_factor_map(ax, result, i, j, _("Correspondence analysis"))
        fig.tight_layout()
    return fig


def ca_coordinate_rows(result: dict, n_axes: int = None) -> list:
    """CSV rows of the form coordinates: [form, freq, coord per axis, contrib per
    axis, cos2 per axis] for the first n_axes axes (default: all). """

    n_axes = n_axes or len(result["eigenvalues"])
    n_axes = min(n_axes, len(result["eigenvalues"]))
    rows = []
    for k, label in enumerate(result["row_labels"]):
        row = [label, int(result["row_freq"][k])]
        row += [round(float(result["row_coords"][k, a]), 6) for a in range(n_axes)]
        row += [round(float(result["row_contrib"][k, a]), 6) for a in range(n_axes)]
        row += [round(float(result["row_cos2"][k, a]), 6) for a in range(n_axes)]
        rows.append(row)
    return rows


def indicator_matrix(segments: list, variables: list, min_count: int = 1) -> tuple:
    """Disjunctive (indicator) matrix of categorical partition variables.

    Args:
        segments: list of segment dicts from irastats.corpus.build_segments
        variables: list of variable keys ("code", "case", "document",
            "file:<name>", "case:<name>")
        min_count: drop the modalities of a variable with fewer than min_count
            segments (per variable, not per matrix)
    Returns:
        (row_labels, col_labels, matrix, col_variable): one row per segment
        (labelled by document, case or segment index), one column per
        "variable=modality" with a non-empty value, matrix a sparse csr of 0/1,
        col_variable the variable key of each column.
    """

    row_labels = []
    rows = []
    for i, segment in enumerate(segments):
        label = segment.get("document") or segment.get("case") or f"segment {i}"
        row_labels.append(label)
        values = segment.get("variables", {})
        rows.append({var: str(values.get(var, "")) for var in variables})

    col_labels = []
    col_variable = []
    for var in variables:
        counts = {}
        for row in rows:
            value = row[var]
            if value != "":
                counts[value] = counts.get(value, 0) + 1
        for modality in sorted(counts):
            if counts[modality] >= min_count:
                col_labels.append(f"{var}={modality}")
                col_variable.append(var)
    col_index = {label: j for j, label in enumerate(col_labels)}

    row_indices = []
    col_indices = []
    for i, row in enumerate(rows):
        for var in variables:
            value = row[var]
            if value != "":
                label = f"{var}={value}"
                if label in col_index:
                    row_indices.append(i)
                    col_indices.append(col_index[label])
    data = np.ones(len(row_indices), dtype=np.int64)
    matrix = sparse.csr_matrix(
        (data, (np.array(row_indices, dtype=np.int64), np.array(col_indices, dtype=np.int64))),
        shape=(len(segments), len(col_labels)),
    )
    return row_labels, col_labels, matrix, col_variable


def multiple_correspondence_analysis(segments: list, variables: list, min_count: int = 1,
                                     cancel_check=None) -> dict:
    """Multiple correspondence analysis (MCA / AFCM) of categorical variables.

    MCA is the correspondence analysis of the indicator (disjunctive) matrix:
    rows are the segments (individuals), columns the "variable=modality" dummy
    columns. The total inertia of the indicator-matrix CA is (m - Q) / Q, with
    m the number of modalities (columns) and Q the number of variables. In
    addition to the plain CA result, the dict carries the MCA fields:
    n_variables (Q), individual_labels and col_variable.

    Args:
        segments: list of segment dicts from irastats.corpus.build_segments
        variables: list of variable keys to include
        min_count: drop modalities with fewer than min_count segments
        cancel_check: optional callable returning True to abort (AnalysisCancelled)
    Returns:
        The correspondence_analysis result dict with the extra MCA keys.
    """

    if not variables:
        raise ValueError("MCA requires at least one variable")
    row_labels, col_labels, matrix, col_variable = indicator_matrix(segments, variables, min_count=min_count)
    if not col_labels:
        raise ValueError(_("The selected variables have no values in the corpus."))
    if cancel_check is not None and cancel_check():
        raise AnalysisCancelled()
    # indicator_matrix only returns modalities with segments; the segments
    # without any value are dropped by correspondence_analysis
    result = correspondence_analysis(matrix, row_labels=row_labels, col_labels=col_labels)
    result["n_variables"] = len(variables)
    result["individual_labels"] = result["row_labels"]
    result["col_variable"] = col_variable
    return result


def mca_modality_rows(result: dict, n_axes: int = None) -> list:
    """CSV rows of the modality (column) coordinates: [modality, variable, freq,
    coord per axis, contrib per axis, cos2 per axis] for the first n_axes axes. """

    n_axes = n_axes or len(result["eigenvalues"])
    n_axes = min(n_axes, len(result["eigenvalues"]))
    rows = []
    for k, label in enumerate(result["col_labels"]):
        row = [label, result["col_variable"][k], int(result["col_freq"][k])]
        row += [round(float(result["col_coords"][k, a]), 6) for a in range(n_axes)]
        row += [round(float(result["col_contrib"][k, a]), 6) for a in range(n_axes)]
        row += [round(float(result["col_cos2"][k, a]), 6) for a in range(n_axes)]
        rows.append(row)
    return rows


def plot_mca(result: dict, axes=(0, 1), top_modalities: int = 40, figsize=(10, 8),
             show_individuals: bool = True) -> Figure:
    """Factor map of a multiple correspondence analysis: modalities (columns, red)
    annotated, individuals (rows, light gray) optionally shown as points. With a
    single axis the height only keeps the labels apart. """

    from ..cjk_fonts import matplotlib_cjk_font_context
    with matplotlib_cjk_font_context():
        fig = Figure(figsize=figsize)
        ax = fig.add_subplot(111)
        n_axes = result["col_coords"].shape[1]
        i = min(axes[0], n_axes - 1)
        j = min(axes[1], n_axes - 1)
        contrib = result["col_contrib"][:, i] + (result["col_contrib"][:, j] if i != j else 0)
        annotated = np.argsort(-contrib, kind="stable")[:top_modalities]
        F = result["row_coords"][:, [i, j]].copy()
        G = result["col_coords"][:, [i, j]].copy()
        if i == j:
            F[:, 1] = 0
            G[:, 1] = 0
            G[annotated, 1] = _spread_heights(G[annotated, 0])
        if show_individuals:
            ax.scatter(F[:, 0], F[:, 1], s=12, c="#bbbbbb", label=_("individuals"), zorder=2)
        ax.scatter(G[:, 0], G[:, 1], s=120, c="#e14b31", marker="s", label=_("modalities"), zorder=3)
        _annotate_points(ax, G[annotated], [chart_label(result["col_labels"][k], 40) for k in annotated], 8,
                         fontsize=8, color="#e14b31")
        _finish_factor_map(ax, result, i, j, _("Multiple correspondence analysis"))
        fig.tight_layout()
    return fig
