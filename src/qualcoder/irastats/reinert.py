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

"""Reinert descending hierarchical classification (CHD), as in IRaMuTeQ.

Method (Reinert 1983, "Une methode de classification descendante des enonces
d'un corpus", and Reinert 1990): the corpus is segmented into segments
of about `size` occurrences, bounded by strong punctuation
when possible; a presence/absence matrix of the active forms x UCI is built; the
CHD then repeatedly splits the largest class into the two sub-classes with the
highest chi-square between them. The UCI are ordered on the first axis of a
correspondence analysis, every cut of that order is tried, and the best one is
refined by moving single UCI to the other class until stabilisation. A form that
is specific to one side of a split is no longer used to divide the other side.
The result does not depend on the order of the documents. This is NOT a k-means.

Outputs (IRaMuTeQ-like): class count, sizes, chi-square of the classification
and chi2/df ratio, share of classified UCI, class profiles (characteristic forms
with signed chi-square specificities, on the number of UCI containing the form),
the most representative UCI of each class, and a correspondence analysis of
forms x classes.
"""

import logging
import re

import numpy as np
from scipy import sparse
from scipy.sparse.linalg import ArpackError, LinearOperator, svds

from .ca import correspondence_analysis
from .errors import AnalysisCancelled
from .lexicon import LexicalTable, build_lexical_table, require_active_forms
from .specificites import chi2_statistic
from .text import TOKEN_RE, tokenize

logger = logging.getLogger(__name__)

SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?;:])\s+|(?<=[。！？；])\s*|\n+")

# a form stays in a class only if it is in this many of its UCI...
MIN_FORM_UCI = 3
# ...and is not under-represented there with a contingency coefficient above this
MAX_CONTINGENCY = 0.3


def split_sentences(text: str) -> list:
    """Split a text into sentences at strong punctuation and line breaks. """

    return [part for part in SENTENCE_SPLIT_RE.split(text or "") if part.strip()]


def _sentence_spans(text: str) -> list:
    """(start, end) of each sentence of text, as split by split_sentences. """

    spans = []
    start = 0
    for separator in SENTENCE_SPLIT_RE.finditer(text):
        spans.append((start, separator.start()))
        start = separator.end()
    spans.append((start, len(text)))
    return [(s, e) for s, e in spans if text[s:e].strip()]


def _token_ranges(text: str, start: int, end: int, language: str = None) -> list:
    """(start, end) of the tokens of a sentence; Chinese runs are segmented into words. """

    ranges = []
    for match in TOKEN_RE.finditer(text, start, end):
        if language != "zh":
            ranges.append(match.span())
            continue
        position = match.start()
        for word in tokenize(match.group(), lowercase=False, drop_numbers=False, language=language):
            position = text.index(word, position)
            ranges.append((position, position + len(word)))
            position += len(word)
    return ranges


def split_uci(text: str, size: int = 40, language: str = None) -> list:
    """Split a text into segments of about `size`
    occurrences, cut at sentence boundaries when possible; a sentence longer
    than `size` is hard-cut every `size` tokens.

    Args:
        text: raw text
        size: target number of occurrences per UCI (IRaMuTeQ default ~40)
        language: optional 2-letter ISO code (e.g. "zh" for CJK segmentation)
    Returns:
        List of UCI texts, as written in the source (punctuation kept).
    """

    if size < 1:
        raise ValueError("size must be >= 1")
    text = text or ""
    units = []  # [first token start, end, token count]
    current = None
    for sentence_start, sentence_end in _sentence_spans(text):
        tokens = _token_ranges(text, sentence_start, sentence_end, language)
        if not tokens:
            continue
        sentence = text[sentence_start:sentence_end]
        sentence_end = sentence_start + len(sentence.rstrip())
        # keep opening punctuation such as "¿" or quotes
        sentence_start += len(sentence) - len(sentence.lstrip())
        if len(tokens) > size:
            if current:
                units.append(current)
                current = None
            for i in range(0, len(tokens), size):
                chunk = tokens[i:i + size]
                start = sentence_start if i == 0 else chunk[0][0]
                end = sentence_end if i + size >= len(tokens) else chunk[-1][1]
                units.append([start, end, len(chunk)])
        elif current and current[2] + len(tokens) > size:
            units.append(current)
            current = [sentence_start, sentence_end, len(tokens)]
        elif current:
            current[1] = sentence_end
            current[2] += len(tokens)
        else:
            current = [sentence_start, sentence_end, len(tokens)]
    if current:
        units.append(current)
    return [text[start:end] for start, end, _count in units]


def build_uci_segments(segments: list, size: int = 40, language: str = None) -> list:
    """Segment every corpus segment into UCI; each UCI inherits the variables, the
    document and the cases of its source segment. A case with only a part of the
    segment is not inherited, as its place is not known here. Returns a list of
    segment dicts usable with build_lexical_table. """

    uci_segments = []
    for segment in segments:
        cases = [case for case in segment.get("cases", []) if case["whole"]]
        for uci_text in split_uci(segment["text"], size=size, language=language):
            uci_segments.append({"text": uci_text, "document": segment.get("document", ""),
                                 "codes": segment.get("codes", []), "cases": cases,
                                 "variables": dict(segment["variables"])})
    return uci_segments


def chi2_contingency(counts: np.ndarray) -> float:
    """Classic chi-square of a contingency table of counts (marginals included):
    sum((obs - exp)^2 / exp). """

    counts = np.asarray(counts, dtype=float)
    total = counts.sum()
    if total == 0:
        return 0.0
    row = counts.sum(axis=1)
    col = counts.sum(axis=0)
    expected = np.outer(row, col) / total
    mask = expected > 0
    return float(((counts[mask] - expected[mask]) ** 2 / expected[mask]).sum())


def _first_axis(matrix: sparse.csr_matrix) -> np.ndarray:
    """Coordinates of the columns on the first axis of the correspondence analysis
    of a matrix without empty rows or columns. """

    total = matrix.sum()
    row = np.asarray(matrix.sum(axis=1)).ravel() / total
    col = np.asarray(matrix.sum(axis=0)).ravel() / total
    root_row, root_col = np.sqrt(row), np.sqrt(col)
    scaled = (sparse.diags(1 / root_row) @ (matrix / total) @ sparse.diags(1 / root_col)).tocsr()
    # start from the forms, so that the axis does not depend on the order of the UCI
    start = np.random.default_rng(0).normal(size=scaled.shape[0])
    if min(scaled.shape) > 50:
        def matvec(x):
            return scaled @ x.ravel() - root_row * (root_col @ x.ravel())

        def rmatvec(y):
            return scaled.T @ y.ravel() - root_col * (root_row @ y.ravel())

        operator = LinearOperator(scaled.shape, matvec=matvec, rmatvec=rmatvec, dtype=float)
        try:
            u, _s, vt = svds(operator, k=1, v0=start if scaled.shape[0] < scaled.shape[1] else rmatvec(start))
            return (start @ u) @ vt / root_col
        except ArpackError as err:  # e.g. one-word segments, whose axes all have the same weight
            logger.warning(err)
    u, s, vt = np.linalg.svd(scaled.toarray() - np.outer(root_row, root_col), full_matrices=False)
    first = s > s[0] * (1 - 1e-9)  # several axes can share the first place
    return (start @ u[:, first]) @ vt[first] / root_col


def best_binary_split(matrix: sparse.csr_matrix, max_iter: int = 100, cancel_check=None):
    """Binary partition of the columns (UCI) of `matrix` maximizing the
    chi-square between the two classes.

    The UCI are ordered on the first axis of a correspondence analysis and every
    cut of that order is tried. From the best one, each UCI is moved to the other
    class while the chi-square increases. The class counts are updated in place,
    so trying a UCI only costs its own forms.

    Args:
        matrix: forms x UCI sparse matrix
        max_iter: maximum reassignment passes
        cancel_check: optional callable returning True when the computation
            must be aborted (raises AnalysisCancelled)
    Returns:
        (labels, chi2) with labels a 0/1 array over the columns, or
        (None, 0.0) if fewer than 2 columns. Columns without any form get 0.
    """

    if matrix.shape[1] < 2:
        return None, 0.0
    all_labels = np.zeros(matrix.shape[1], dtype=int)
    used_rows = np.where(np.asarray(matrix.sum(axis=1)).ravel() > 0)[0]
    used_cols = np.where(np.asarray(matrix.sum(axis=0)).ravel() > 0)[0]
    if len(used_cols) < 2:
        return all_labels, 0.0
    counts = matrix[used_rows][:, used_cols].astype(float).tocsc()
    if len(used_rows) < 2:
        return all_labels, 0.0
    starts, rows, values = counts.indptr, counts.indices, counts.data
    order = np.argsort(_first_axis(counts.tocsr()), kind="stable")
    row_totals = np.asarray(counts.sum(axis=1)).ravel()
    weights = 1 / row_totals
    total = row_totals.sum()
    # chi2 = total * (score - 1), score being the sum over the two classes of
    # (sum of count^2 / row total) / class total
    observed = np.stack([row_totals.copy(), np.zeros_like(row_totals)])
    squares = [float((row_totals ** 2 * weights).sum()), 0.0]
    totals = [float(total), 0.0]

    def score(class_squares, class_totals):
        return sum(q / t for q, t in zip(class_squares, class_totals) if t > 0)

    def moved(column, source):
        """Forms and counts of a UCI, and the class sums once it has left source. """

        i, x = rows[starts[column]:starts[column + 1]], values[starts[column]:starts[column + 1]]
        w = weights[i]
        new_squares, new_totals = list(squares), list(totals)
        new_squares[source] += float(((x - 2 * observed[source][i]) * x * w).sum())
        new_squares[1 - source] += float(((x + 2 * observed[1 - source][i]) * x * w).sum())
        new_totals[source] -= float(x.sum())
        new_totals[1 - source] += float(x.sum())
        return i, x, new_squares, new_totals

    best_score, best_cut = -1.0, 0
    for cut, column in enumerate(order[:-1], start=1):
        if cancel_check is not None and cancel_check():
            raise AnalysisCancelled()
        i, x, squares, totals = moved(column, 0)
        observed[0][i] -= x
        observed[1][i] += x
        value = score(squares, totals)
        if value > best_score + 1e-12:
            best_score, best_cut = value, cut
    labels = np.zeros(len(order), dtype=int)
    labels[order[:best_cut]] = 1
    observed = np.stack([np.asarray(counts[:, labels == cls].sum(axis=1)).ravel() for cls in (0, 1)])
    squares = [float((observed[cls] ** 2 * weights).sum()) for cls in (0, 1)]
    totals = [float(observed[cls].sum()) for cls in (0, 1)]
    sizes = [int((labels == 0).sum()), int((labels == 1).sum())]
    current = score(squares, totals)
    for _pass in range(max_iter):
        improved = False
        for column in order:
            if cancel_check is not None and cancel_check():
                raise AnalysisCancelled()
            source = labels[column]
            if sizes[source] <= 1:  # never empty a class
                continue
            i, x, new_squares, new_totals = moved(column, source)
            value = score(new_squares, new_totals)
            if value > current + 1e-12:
                observed[source][i] -= x
                observed[1 - source][i] += x
                squares, totals, current = new_squares, new_totals, value
                labels[column] = 1 - source
                sizes[source] -= 1
                sizes[1 - source] += 1
                improved = True
        if not improved:
            break
    all_labels[used_cols] = labels
    chi2 = total * (current - 1)
    return all_labels, float(chi2) if chi2 > 1e-9 else 0.0


def _forms_kept(presence: sparse.csr_matrix, labels: np.ndarray) -> list:
    """For each side of a split, which forms (rows) still take part in dividing it:
    in at least MIN_FORM_UCI of its UCI and not specific to the other side. """

    inside = np.stack([np.asarray(presence[:, labels == cls].sum(axis=1)).ravel() for cls in (0, 1)])
    side_totals = inside.sum(axis=1)
    total = side_totals.sum()
    expected = np.outer(side_totals, inside.sum(axis=0)) / total
    chi2 = chi2_statistic(inside[0], inside[1], side_totals[0] - inside[0], side_totals[1] - inside[1])
    contingency = np.sqrt(chi2 / (chi2 + total))
    return [(inside[cls] >= MIN_FORM_UCI) & ~((contingency > MAX_CONTINGENCY) & (inside[cls] < expected[cls]))
            for cls in (0, 1)]


def reinert_classification(table: LexicalTable, uci_texts: list = None, max_classes: int = 10,
                           min_class_size: int = 0, max_iter: int = 100, cancel_check=None,
                           uci_documents: list = None) -> dict:
    """Reinert CHD on a forms x UCI lexical table.

    At each step the largest class is split, until there are max_classes. Classes
    that end up below min_class_size are not kept: when both sides of a split are
    too small the split is undone, otherwise their UCI stay unclassified.

    Args:
        table: LexicalTable whose columns are UCI (built with
            build_lexical_table(build_uci_segments(segments, size), min_freq=...))
        uci_texts: text of each UCI (defaults to table.segment_texts)
        max_classes: maximum number of classes (IRaMuTeQ default ~10)
        min_class_size: minimum number of UCI of a class. 0 = automatic: a tenth of
            the UCI (less when more than 10 classes are asked), as in IRaMuTeQ
        max_iter: maximum reassignment iterations per split
        cancel_check: optional callable returning True to abort (AnalysisCancelled)
        uci_documents: document name of each UCI, copied to the representative UCI
    Returns:
        dict with n_classes, uci_texts, class_of_uci (0 = unclassified), chi2, df,
        chi2_ratio, n_classified, classified_percent, classes (list of dicts: id,
        uci_indices, size, chi2, profile, representative_ucis),
        tree, ca (correspondence analysis of forms x classes), table, params.
        UCI without any active form cannot be classified, as in IRaMuTeQ.
    """

    matrix = table.active_matrix
    forms = list(table.active_forms)
    if uci_texts is None:
        uci_texts = list(table.segment_texts)
    n = matrix.shape[1]
    require_active_forms(table)
    presence = (matrix > 0).astype(np.int64).tocsr()
    classifiable = np.where(np.asarray(presence.sum(axis=0)).ravel() > 0)[0]
    if len(classifiable) < 2:
        raise ValueError(_("Too few text segments contain active forms to classify them."))
    min_size = min_class_size if min_class_size > 0 else max(1, round(len(classifiable) / max(max_classes, 10)))
    min_size = min(min_size, len(classifiable))

    # --- successive splits of the largest class ---
    tree = {"indices": classifiable, "forms": np.arange(len(forms)), "children": None, "chi2": 0.0}
    leaves = [tree]
    finished = []
    while leaves and len(leaves) + len(finished) < max_classes:
        leaf = leaves.pop(max(range(len(leaves)), key=lambda i: len(leaves[i]["indices"])))
        labels, chi2 = None, 0.0
        if len(leaf["indices"]) > min_size and len(leaf["forms"]) > 1:
            block = presence[leaf["forms"]][:, leaf["indices"]]
            # a UCI left without any form cannot be assigned to one of the sides
            with_forms = np.asarray(block.sum(axis=0)).ravel() > 0
            block = block[:, with_forms]
            labels, chi2 = best_binary_split(block, max_iter=max_iter, cancel_check=cancel_check)
        if labels is None or chi2 <= 0:
            finished.append(leaf)
            continue
        kept = _forms_kept(block, labels)
        leaf["chi2"] = chi2
        leaf["children"] = [{"indices": leaf["indices"][with_forms][labels == cls], "forms": leaf["forms"][kept[cls]],
                             "children": None, "chi2": 0.0} for cls in (0, 1)]
        leaves.extend(leaf["children"])

    def prune(node):
        """The node without the classes that are too small, or None. """

        if node["children"] is not None:
            children = [child for child in map(prune, node["children"]) if child is not None]
            if len(children) == 2:
                return {"indices": node["indices"].tolist(), "children": children, "chi2": node["chi2"]}
            if children:
                return children[0]
        if len(node["indices"]) < min_size:
            return None
        return {"indices": node["indices"].tolist(), "children": None, "chi2": 0.0}

    tree = prune(tree)

    # --- classes, by decreasing size ---
    leaves = []

    def collect(node, parent_chi2=0.0):
        if node["children"] is None:
            leaves.append((node, parent_chi2))
        else:
            for child in node["children"]:
                collect(child, node["chi2"])

    collect(tree)
    leaves.sort(key=lambda item: -len(item[0]["indices"]))
    class_of_uci = [0] * n
    membership = np.zeros((n, len(leaves)), dtype=np.int64)
    for class_id, (node, _parent_chi2) in enumerate(leaves, start=1):
        membership[node["indices"], class_id - 1] = 1
        for idx in node["indices"]:
            class_of_uci[idx] = class_id
    n_classified = int(membership.sum())
    sizes = membership.sum(axis=0)
    inside = np.asarray(presence @ membership)  # forms x classes, number of UCI
    form_totals = inside.sum(axis=1)
    chi2 = chi2_contingency(inside.T)
    df = max((len(leaves) - 1) * (matrix.shape[0] - 1), 1)
    # signed chi2 of each form in each class, on the number of UCI containing it
    outside = form_totals[:, None] - inside
    signed = (np.sign(inside * n_classified - form_totals[:, None] * sizes)
              * chi2_statistic(inside, outside, sizes - inside, n_classified - sizes - outside))
    frequencies = np.asarray(matrix.sum(axis=1)).ravel()

    classes = []
    for k, (node, parent_chi2) in enumerate(leaves):
        if cancel_check is not None and cancel_check():
            raise AnalysisCancelled()
        values = signed[:, k]
        # over-represented forms first, then by decreasing chi2
        ranking = np.lexsort((-np.abs(values), values <= 0))
        profile = [{"forme": forms[i], "frequence": int(frequencies[i]), "chi2": float(abs(values[i])),
                    "valeur": float(values[i])} for i in ranking if values[i] != 0]
        # representative UCI: highest sum of the signed specificities of their forms
        indices = np.array(node["indices"])
        scores = np.asarray(presence[:, indices].T @ values).ravel()
        representative = [{"uci_index": int(indices[j]), "text": uci_texts[indices[j]], "score": float(scores[j]),
                           "document": uci_documents[indices[j]] if uci_documents else ""}
                          for j in np.argsort(-scores, kind="stable")[:5]]
        classes.append({"id": k + 1, "uci_indices": node["indices"], "size": len(node["indices"]),
                        "chi2": chi2_contingency(np.vstack([inside[:, k], form_totals - inside[:, k]])),
                        "split_chi2": parent_chi2, "profile": profile[:50],
                        "representative_ucis": representative})

    # AFC forms x classes
    ca = correspondence_analysis(sparse.csr_matrix(np.asarray(matrix @ membership)), row_labels=forms,
                                 col_labels=[_("Class") + f" {c['id']}" for c in classes])

    return {
        "n_classes": len(classes),
        "uci_texts": list(uci_texts),
        "class_of_uci": class_of_uci,
        "chi2": chi2,
        "df": df,
        "chi2_ratio": chi2 / df,
        "n_classified": n_classified,
        "classified_percent": 100.0 * n_classified / n,
        "classes": classes,
        "tree": tree,
        "ca": ca,
        "table": table,
        "params": {"max_classes": max_classes, "min_class_size": min_size, "max_iter": max_iter},
    }


CLASS_PALETTE = ["#e14b31", "#22a7f0", "#26CC00", "#ab3da9", "#FFA600", "#009C1A",
                 "#283593", "#c2185b", "#5d4037", "#00897b"]


def draw_dendrogram(result: dict, figsize=(10, 7), top_forms: int = 5):
    """Dendrogram of the CHD binary tree (IRaMuTeQ style): leaves are the classes,
    each with its own color and labelled with its id, UCI count and most
    representative forms (top of the class profile); internal nodes are the
    dichotomic splits at height = their chi-square. Returns a matplotlib Figure
    (no backend needed).
    """

    from matplotlib.figure import Figure

    tree = result["tree"]
    class_by_uci = {index: cls for cls in result["classes"] for index in cls["uci_indices"]}

    def color_of(node):
        return CLASS_PALETTE[(class_by_uci[node["indices"][0]]["id"] - 1) % len(CLASS_PALETTE)]

    from ..cjk_fonts import matplotlib_cjk_font_context
    with matplotlib_cjk_font_context():
        fig = Figure(figsize=figsize)
        ax = fig.add_subplot(111)
        positions = {}
        leaves = []

        def layout(node):
            if node["children"] is None:
                positions[id(node)] = (float(len(leaves)), 0.0)
                leaves.append(node)
            else:
                children = [layout(child) for child in node["children"]]
                # a split is always drawn above the splits it contains
                height = max([float(node["chi2"])] + [1.03 * y for _x, y in children])
                positions[id(node)] = (sum(x for x, _y in children) / len(children), height)
            return positions[id(node)]

        def draw(node):
            if node["children"] is None:
                return
            x, y = positions[id(node)]
            for child in node["children"]:
                cx, cy = positions[id(child)]
                # leaf branches take the color of their class, internal branches stay gray
                color = color_of(child) if child["children"] is None else "#555555"
                width = 1.8 if child["children"] is None else 1.2
                ax.plot([cx, cx], [cy, y], color=color, linewidth=width)
                ax.plot([cx, x], [y, y], color=color, linewidth=width)
                draw(child)
            ax.annotate(f"{node['chi2']:.1f}", (x, y), fontsize=7, ha="center", va="bottom")

        layout(tree)
        draw(tree)
        fontsize = 8 if len(leaves) <= 10 else 7 if len(leaves) <= 14 else 6
        n_classified = sum(cls["size"] for cls in result["classes"])
        for leaf in leaves:
            cls = class_by_uci[leaf["indices"][0]]
            x, _y = positions[id(leaf)]
            # most representative = over-represented forms first (valeur > 0)
            positive = [p for p in cls["profile"] if p["valeur"] > 0]
            shown = positive[:top_forms] if positive else cls["profile"][:top_forms]
            # horizontal block under the branch, as in the IRaMuTeQ dendrogram
            label = (_("Class") + f" {cls['id']}\n{cls['size']} ({100 * cls['size'] / n_classified:.0f}%)\n"
                     + "\n".join(str(p["forme"])[:16] for p in shown))
            ax.annotate(label, (x, 0.0), xytext=(0, -4), textcoords="offset points", fontsize=fontsize, rotation=0,
                        ha="center", va="top", color=color_of(leaf), annotation_clip=False)
        ax.set_ylabel("chi2")
        ax.set_xticks([])
        ax.set_xlim(-0.6, max(len(leaves) - 0.4, 0.6))
        # leave room below the axis for the horizontal word blocks
        ymax = max([y for _x, y in positions.values()] + [1.0])
        ax.set_ylim(-0.055 * (top_forms + 2) * ymax, ymax * 1.08)
        ax.set_yticks([tick for tick in ax.get_yticks() if 0 <= tick <= ymax * 1.08])
        ax.set_title(_("Reinert classification dendrogram"))
        fig.tight_layout()
    return fig


def reinert_from_segments(segments: list, size: int = 40, min_freq: int = 3, max_classes: int = 10,
                          min_class_size: int = 0, max_iter: int = 100, language: str = "fr",
                          stem: bool = False, stopwords: set = None,
                          custom_stopwords_path: str = None, function_words: str = "remove",
                          cancel_check=None) -> dict:
    """Full Reinert pipeline from corpus segments: UCI segmentation, forms x UCI
    matrix of the active forms (frequency >= min_freq), then the CHD.

    Defaults follow IRaMuTeQ: UCI ~ 40 occurrences, at most ~10 classes, active
    forms with frequency >= 3, automatic minimum class size.
    """

    uci_segments = build_uci_segments(segments, size=size, language=language)
    if not uci_segments:
        raise ValueError(_("No text segment in the corpus."))
    table = build_lexical_table(uci_segments, language=language, min_freq=min_freq, stem=stem,
                                stopwords=stopwords, custom_stopwords_path=custom_stopwords_path,
                                function_words=function_words)
    return reinert_classification(table, uci_texts=[s["text"] for s in uci_segments],
                                  max_classes=max_classes, min_class_size=min_class_size,
                                  max_iter=max_iter, cancel_check=cancel_check,
                                  uci_documents=[s["document"] for s in uci_segments])
