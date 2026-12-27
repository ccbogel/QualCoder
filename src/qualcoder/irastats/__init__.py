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

"""
irastats: text statistics in the style of the IRaMuTeQ software.

This package is pure Python (no Qt imports) so that every computation engine
can be unit-tested without a GUI:

- corpus: build the analysable corpus (segments with variables) from a
  QualCoder project database, and export it to the IRaMuTeQ text format.
- text: tokenisation, normalisation, stopwords and light stemming.
- function_words: articles, pronouns, prepositions... of each language.
- lexicon: sparse lexical table (forms x segments), active/supplementary forms.
- descstats: descending (lexicometric) statistics.
- specificites: chi-square or hypergeometric specificities per partition variable.
- keyness: characteristic forms (keyness) per modality or per Reinert class,
  with chi2, log-likelihood ratio, frequency and docprop measures.
- ca: correspondence analysis (CA) via SVD, and multiple correspondence
  analysis (MCA / AFCM) of the partition variables.
- concordance: KWIC concordance (concordancier) over the segments.
- crosstabs: crosstabs of partition variables with chi-square and McNemar tests.
- similarity: similarity graph of co-occurring forms.
- reinert: Reinert descending hierarchical classification (CHD).
- report_html: HTML rendering helpers for the reports.
- report_odt: ODT (word processor document) rendering helpers for the reports.
"""

from .errors import AnalysisCancelled
from .corpus import (
    build_segments,
    build_coded_segments,
    build_case_segments,
    build_document_segments,
    build_corpus_segments,
    project_variables,
    variable_values,
    available_variables,
    iramuteq_token,
    segment_to_iramuteq,
    format_iramuteq,
    export_iramuteq,
    parse_iramuteq,
    iramuteq_to_rows,
)
from .text import tokenize, load_stopwords, light_stem, normalize_tokens, segment_tokens
from .lexicon import LexicalTable, build_lexical_table
from .descstats import descendant_statistics, frequency_rows, hapax_rows, variable_rows
from .specificites import chi2_statistic, modalities_of, specificities, specificity_rows
from .similarity import (
    cooccurrence,
    similarity_matrix,
    build_graph,
    detect_communities,
    halo_neighbors,
    draw_similarity_graph,
)
from .ca import (
    correspondence_analysis,
    lexical_table_by_variable,
    plot_ca,
    ca_coordinate_rows,
    indicator_matrix,
    multiple_correspondence_analysis,
    mca_modality_rows,
    plot_mca,
)
from .concordance import find_matches, concordance, concordance_rows
from .keyness import MEASURES, lr_statistic, keyness, reinert_keyness, keyness_rows
from .crosstabs import (
    is_paired_2x2,
    frequency_table,
    frequency_table_rows,
    contingency_table,
    crosstab,
    crosstab_rows,
    chi2_test,
    mcnemar_test,
)
from .reinert import (
    split_sentences,
    split_uci,
    build_uci_segments,
    chi2_contingency,
    best_binary_split,
    reinert_classification,
    reinert_from_segments,
    draw_dendrogram,
)

__all__ = [
    "AnalysisCancelled",
    "build_segments",
    "build_coded_segments",
    "build_case_segments",
    "build_document_segments",
    "build_corpus_segments",
    "project_variables",
    "variable_values",
    "available_variables",
    "iramuteq_token",
    "segment_to_iramuteq",
    "format_iramuteq",
    "export_iramuteq",
    "parse_iramuteq",
    "iramuteq_to_rows",
    "tokenize",
    "load_stopwords",
    "light_stem",
    "normalize_tokens",
    "segment_tokens",
    "LexicalTable",
    "build_lexical_table",
    "descendant_statistics",
    "frequency_rows",
    "hapax_rows",
    "variable_rows",
    "chi2_statistic",
    "modalities_of",
    "specificities",
    "specificity_rows",
    "cooccurrence",
    "similarity_matrix",
    "build_graph",
    "detect_communities",
    "halo_neighbors",
    "draw_similarity_graph",
    "correspondence_analysis",
    "lexical_table_by_variable",
    "plot_ca",
    "ca_coordinate_rows",
    "indicator_matrix",
    "multiple_correspondence_analysis",
    "mca_modality_rows",
    "plot_mca",
    "find_matches",
    "concordance",
    "concordance_rows",
    "MEASURES",
    "lr_statistic",
    "keyness",
    "reinert_keyness",
    "keyness_rows",
    "is_paired_2x2",
    "frequency_table",
    "frequency_table_rows",
    "contingency_table",
    "crosstab",
    "crosstab_rows",
    "chi2_test",
    "mcnemar_test",
    "split_sentences",
    "split_uci",
    "build_uci_segments",
    "chi2_contingency",
    "best_binary_split",
    "reinert_classification",
    "reinert_from_segments",
    "draw_dendrogram",
]
