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

"""BERT-based topic modeling of the corpus (BERTopic-style), pure Python.

Pipeline (Grootendorst 2022, "BERTopic: Neural Topic Modeling with a Class-based
TF-IDF procedure", https://arxiv.org/abs/2203.05794), implemented with the
dependencies already used by QualCoder's AI features:
- embeddings: sentence-transformers (BERT-based), imported lazily so the rest of
  the module works and is testable without it;
- clustering: scikit-learn KMeans on L2-normalized embeddings (HDBSCAN if the
  optional package is installed), with a numpy fallback;
- topic words: class-based TF-IDF (c-TF-IDF).

The embedding models are only downloaded on request, from the model manager
(embedding_models.py).

If the optional `bertopic` package is installed, the same corpus can be run
through it for comparison (see the PR description); this module is the
dependency-light default.
"""

import logging
import os
from contextlib import contextmanager
from dataclasses import replace

import numpy as np

from .irastats.ca import chart_label
from .irastats.errors import AnalysisCancelled
from .irastats.function_words import load_function_words
from .irastats.text import segment_tokens

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "paraphrase-multilingual-MiniLM-L12-v2"
AI_MODEL = "intfloat/multilingual-e5-large"  # downloaded by QualCoder's AI setup
# same folder as AiVectorstore.cache_folder (ai_vectorstore.py)
AI_MODELS_FOLDER = os.path.join(os.path.expanduser("~"), ".cache", "torch", "sentence_transformers")
# same files as AiVectorstore.model_files, so the AI features and Topics share one copy
E5_MODEL_FILES = [
    "1_Pooling/config.json", ".gitattributes", "config.json", "modules.json", "pytorch_model.bin",
    "README.md", "sentence_bert_config.json", "sentencepiece.bpe.model", "special_tokens_map.json",
    "tokenizer.json", "tokenizer_config.json",
]
WEIGHT_FILES = ("model.safetensors", "pytorch_model.bin")


# default embedding context in tokens; the models used here support up to 512
# positions, so whole documents are not reduced to their first 128 tokens
DEFAULT_MAX_TOKENS = 512
# about as many words as fit in DEFAULT_MAX_TOKENS
MAX_WORDS_READ = 350


class ModelNotDownloaded(RuntimeError):
    """The embedding model is not on this computer; Topics never downloads it on its own. """


class DownloadCancelled(Exception):
    """The user cancelled a model download. """


def embedding_models() -> list:
    """Models offered in Topics, with what they are good for. """

    return [
        {"name": DEFAULT_MODEL, "repo_id": "sentence-transformers/" + DEFAULT_MODEL, "size": "470 MB",
         "description": _("Light multilingual model (50+ languages). Fast, and good enough for most corpora. "
                          "Recommended to start.")},
        {"name": AI_MODEL, "repo_id": AI_MODEL, "size": "2.2 GB",
         "description": _("Large multilingual model: more precise topics, but slower and heavier. It is the model "
                          "of QualCoder's AI features, so one download serves both.")},
    ]


def model_repo_id(model_name: str) -> str:
    for model in embedding_models():
        if model["name"] == model_name:
            return model["repo_id"]
    return model_name if "/" in model_name else "sentence-transformers/" + model_name


def hub_cache_folder() -> str:
    """Hugging Face cache, where sentence-transformers keeps the models it downloads. """

    try:
        from huggingface_hub import constants
        return constants.HF_HUB_CACHE
    except ImportError:
        return os.path.join(os.path.expanduser("~"), ".cache", "huggingface", "hub")


def _uses_qualcoder_folder(model_name: str) -> bool:
    """e5 lives in QualCoder's AI folder (one copy for Topics and the AI features). """

    return model_repo_id(model_name) == AI_MODEL


def model_folder(model_name: str) -> str:
    """Where a model is downloaded: QualCoder's AI folder for e5, the Hugging Face cache otherwise. """

    repo_id = model_repo_id(model_name)
    if _uses_qualcoder_folder(model_name):
        return os.path.join(AI_MODELS_FOLDER, repo_id.replace("/", "_"))
    return os.path.join(hub_cache_folder(), "models--" + repo_id.replace("/", "--"))


def _qualcoder_folders(model_name: str) -> list:
    """Model folders in QualCoder's AI folder, including those of older sentence-transformers versions. """

    folders = [os.path.join(AI_MODELS_FOLDER, model_repo_id(model_name).replace("/", "_")),
               os.path.join(AI_MODELS_FOLDER, model_name.replace("/", "_"))]
    return list(dict.fromkeys(folders))


def _is_complete_model_folder(folder: str) -> bool:
    has_config = all(os.path.isfile(os.path.join(folder, name)) for name in ("config.json", "modules.json"))
    has_weights = any(os.path.isfile(os.path.join(folder, name)) for name in WEIGHT_FILES)
    return has_config and has_weights


def local_model_path(model_name: str):
    """Folder of a fully downloaded model, or None. Looks in QualCoder's AI folder,
    then in the Hugging Face cache, without any network access. """

    for folder in _qualcoder_folders(model_name):
        if _is_complete_model_folder(folder):
            return folder
    try:
        from huggingface_hub import snapshot_download
        folder = snapshot_download(model_repo_id(model_name), local_files_only=True)
    except Exception:  # not cached, or huggingface_hub missing
        return None
    return folder if _is_complete_model_folder(folder) else None


def model_storage_folder(model_name: str) -> str:
    """Folder holding all the files of a model (the one to show, open or delete). """

    path = local_model_path(model_name)
    if path is None:
        return model_folder(model_name)
    if path in _qualcoder_folders(model_name):
        return path
    return os.path.dirname(os.path.dirname(path))  # <cache>/models--org--name/snapshots/<revision>


def _delete_from_hub_cache(repo_id: str):
    """Delete a model through huggingface_hub: recent versions keep the large files
    outside the folder of the model. """

    from huggingface_hub import scan_cache_dir
    cache = scan_cache_dir(hub_cache_folder())
    # only this model: another one can have a revision with the same hash
    cache = replace(cache, repos=frozenset(repo for repo in cache.repos
                                           if repo.repo_type == "model" and repo.repo_id == repo_id))
    revisions = [revision.commit_hash for repo in cache.repos for revision in repo.revisions]
    if revisions:
        cache.delete_revisions(*revisions).execute()


def delete_model(model_name: str) -> str:
    """Delete the downloaded files of a model. Returns the deleted folder. """

    import gc
    import shutil

    folder = os.path.normpath(model_storage_folder(model_name))
    parent = os.path.dirname(folder)
    in_qualcoder_folder = parent == os.path.normpath(AI_MODELS_FOLDER)
    in_hub_cache = parent == os.path.normpath(hub_cache_folder()) and os.path.basename(folder).startswith("models--")
    if not (in_qualcoder_folder or in_hub_cache):
        raise ValueError("Not a model folder: " + folder)
    gc.collect()  # releases weights mapped by an earlier calculation (locked on Windows)
    if in_hub_cache:
        try:
            _delete_from_hub_cache(model_repo_id(model_name))
        except Exception as err:  # e.g. another model of the cache is damaged
            logger.warning(err)
    if os.path.isdir(folder):
        shutil.rmtree(folder)
    return folder


def model_files_to_download(model_name: str) -> list:
    """Files needed to run a model: config, tokenizer, pooling and one weights file
    (no ONNX or OpenVINO copies). Lists the repository online, except for e5. """

    if model_repo_id(model_name) == AI_MODEL:
        return list(E5_MODEL_FILES)
    from huggingface_hub import list_repo_files
    files = [name for name in list_repo_files(model_repo_id(model_name))
             if ("/" not in name or name.startswith("1_Pooling/")) and not name.endswith((".h5", ".msgpack", ".ot"))]
    if "model.safetensors" in files and "pytorch_model.bin" in files:
        files.remove("pytorch_model.bin")
    return files


def _progress_class(callback, filename: str, is_cancelled):
    """Progress bar class for hf_hub_download: reports the percentage of one file and
    stops the download on cancel (same approach as ai_vectorstore). """

    import io
    from huggingface_hub.utils.tqdm import tqdm as HuggingFaceTqdm

    class FileProgress(HuggingFaceTqdm):
        def __init__(self, *args, **kwargs):
            self.file_total = kwargs.get("total") or 0
            self.file_done = kwargs.get("initial") or 0
            self.last_percent = -1
            kwargs.setdefault("file", io.StringIO())  # no console in the packaged app
            super().__init__(*args, **kwargs)

        def display(self, msg=None, pos=None) -> None:
            """No terminal output: progress is shown in the dialog. """

        def update(self, n=1):
            if is_cancelled():
                raise DownloadCancelled()
            self.file_done += n
            result = super().update(n)
            if self.file_total > 0:
                percent = min(100, round(100 * self.file_done / self.file_total))
                if percent != self.last_percent:
                    self.last_percent = percent
                    callback(filename, percent)
            return result

    return FileProgress


def _is_downloaded_file(model_name: str, filename: str) -> bool:
    if _uses_qualcoder_folder(model_name):
        return os.path.isfile(os.path.join(model_folder(model_name), filename))
    from huggingface_hub import try_to_load_from_cache
    cached = try_to_load_from_cache(model_repo_id(model_name), filename)
    return isinstance(cached, str) and os.path.isfile(cached)


@contextmanager
def _plain_transfer():
    """Without the fast transfer of Hugging Face (Xet), which goes on after a cancel
    until the file is complete. """

    from huggingface_hub import constants
    previous = getattr(constants, "HF_HUB_DISABLE_XET", False)
    constants.HF_HUB_DISABLE_XET = True
    try:
        yield
    finally:
        constants.HF_HUB_DISABLE_XET = previous


def download_model(model_name: str, progress=None, is_cancelled=None) -> str:
    """Download the missing files of a model (see model_folder for where).

    progress(message, file_index, file_count, percent) is called from the
    downloading thread; is_cancelled() is checked between and during files.
    Returns the model folder. """

    import inspect
    from huggingface_hub import hf_hub_download

    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    progress = progress or (lambda *args: None)
    is_cancelled = is_cancelled or (lambda: False)
    files = model_files_to_download(model_name)
    supports_progress = "tqdm_class" in inspect.signature(hf_hub_download).parameters
    for index, filename in enumerate(files, start=1):
        if is_cancelled():
            raise DownloadCancelled()
        if _is_downloaded_file(model_name, filename):
            continue
        progress(filename, index, len(files), 0)
        arguments = {"repo_id": model_repo_id(model_name), "filename": filename}
        if _uses_qualcoder_folder(model_name):
            arguments["local_dir"] = model_folder(model_name)
        if supports_progress:
            arguments["tqdm_class"] = _progress_class(
                lambda name, percent, i=index: progress(name, i, len(files), percent), filename, is_cancelled)
        with _plain_transfer():
            hf_hub_download(**arguments)
        progress(filename, index, len(files), 100)
    return local_model_path(model_name) or model_folder(model_name)


def is_e5_model(model_name: str) -> bool:
    """E5 models expect a "passage: " prefix on the texts to embed. """

    return "e5" in model_name.lower().split("/")[-1].split("-")


def compute_embeddings(texts: list, model_name: str = DEFAULT_MODEL,
                       max_tokens: int = DEFAULT_MAX_TOKENS, cancel_check=None) -> np.ndarray:
    """BERT-based sentence embeddings with sentence-transformers (lazy import).

    Only uses a model already on this computer (see local_model_path) and never
    downloads one: raises ModelNotDownloaded instead. The maximum sequence length
    of the model is raised to `max_tokens` (the default models truncate at 128
    tokens, which would group whole documents by their first lines only).

    Raises ImportError with a clear message when sentence-transformers is not
    available (e.g. AI features not set up).
    """

    if cancel_check is not None and cancel_check():
        raise AnalysisCancelled()
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    try:
        from sentence_transformers import SentenceTransformer
    except ImportError as err:
        raise ImportError(
            "sentence-transformers is required for BERT embeddings "
            "(it is installed with QualCoder's AI features)."
        ) from err
    path = local_model_path(model_name)
    if path is None:
        raise ModelNotDownloaded(model_name)
    model = SentenceTransformer(path)  # a local folder: no network access
    if max_tokens:
        model.max_seq_length = max_tokens
    texts = list(texts)
    if is_e5_model(model_name):
        texts = ["passage: " + text for text in texts]
    # texts of similar length together, in batches small enough to stop between them
    order = sorted(range(len(texts)), key=lambda i: -len(texts[i]))
    embeddings = [None] * len(texts)
    for start in range(0, len(order), 64):
        if cancel_check is not None and cancel_check():
            raise AnalysisCancelled()
        batch = order[start:start + 64]
        for i, vector in zip(batch, model.encode([texts[i] for i in batch], show_progress_bar=False)):
            embeddings[i] = vector
    return np.asarray(embeddings, dtype=float)


def _kmeans_numpy(X: np.ndarray, k: int, seed: int = 42, max_iter: int = 100) -> np.ndarray:
    """Small Lloyd's k-means fallback (numpy only), deterministic with `seed`. """

    rng = np.random.default_rng(seed)
    n = X.shape[0]
    k = max(1, min(k, n))
    centers = X[rng.choice(n, size=k, replace=False)].copy()
    labels = np.full(n, -1, dtype=int)
    for _ in range(max_iter):
        dists = ((X[:, None, :] - centers[None, :, :]) ** 2).sum(axis=2)
        new_labels = dists.argmin(axis=1)
        if np.array_equal(new_labels, labels):
            break
        labels = new_labels
        for c in range(k):
            if (labels == c).any():
                centers[c] = X[labels == c].mean(axis=0)
    return labels


def cluster_embeddings(embeddings, n_clusters: int = None, min_cluster_size: int = 5,
                       seed: int = 42) -> np.ndarray:
    """Cluster the embeddings. Returns an int label per document (-1 = noise).
    Uses HDBSCAN when the optional package is installed, else scikit-learn
    KMeans, else a numpy k-means fallback.

    Args:
        embeddings: (n_docs, dim) array-like
        n_clusters: number of topics; if None, estimated from min_cluster_size
            (n_docs / min_cluster_size, capped at 20, then reduced until the
            topics have the minimum size)
        min_cluster_size: minimum documents per topic; when the number of topics is
            estimated, the documents of smaller groups are noise
        seed: random seed (deterministic results)
    """

    X = np.asarray(embeddings, dtype=float)
    n = X.shape[0]
    if n == 0:
        return np.zeros(0, dtype=int)
    norms = np.linalg.norm(X, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    X = X / norms
    try:
        import hdbscan  # optional
        clusterer = hdbscan.HDBSCAN(min_cluster_size=max(min_cluster_size, 2))
        labels = clusterer.fit_predict(X)
        if len(set(labels)) >= 2:
            return labels
    except ImportError:
        pass

    def kmeans(k):
        try:
            from sklearn.cluster import KMeans
            return KMeans(n_clusters=k, random_state=seed, n_init=10).fit_predict(X)
        except ImportError:
            return _kmeans_numpy(X, k, seed=seed)

    if n_clusters is not None:
        return kmeans(max(1, min(n_clusters, n)))
    k = min(max(2, min(n // max(min_cluster_size, 1), 20)), n)
    while True:
        labels = kmeans(k)
        sizes = np.bincount(labels, minlength=k)
        large_enough = int((sizes >= min_cluster_size).sum())
        if large_enough == k or large_enough < 2:
            break
        k = large_enough
    return np.where(sizes[labels] >= min_cluster_size, labels, -1)


def ctfidf_topics(texts: list, labels, top_n: int = 10, stopwords: set = None,
                  language: str = "fr", stem: bool = False) -> dict:
    """Class-based TF-IDF (c-TF-IDF, as in BERTopic) per topic.

    For each topic c: score(w, c) = (count(w, c) / total_words(c)) * log(1 + n_topics / df(w))
    where df(w) is the number of topics containing w. stem: apply light stemming.
    Returns:
        {label: [(word, score), ...] sorted by decreasing score}, label -1 is noise.
    """

    labels = np.asarray(labels)
    tokenized = [segment_tokens(text, language=language, stopwords=stopwords, stem=stem) for text in texts]
    unique_labels = sorted(set(labels.tolist()))
    topic_labels = [l for l in unique_labels if l != -1]
    n_topics = max(len(topic_labels), 1)
    # per-topic word sets and counts
    label_words = {}
    label_counts = {}
    label_totals = {}
    for label in unique_labels:
        docs = [tokenized[i] for i in range(len(texts)) if labels[i] == label]
        counts = {}
        for d in docs:
            for w in d:
                counts[w] = counts.get(w, 0) + 1
        label_counts[label] = counts
        label_words[label] = set(counts)
        label_totals[label] = sum(len(d) for d in docs) or 1
    # df(w) = number of non-noise topics containing w
    df = {}
    for label in topic_labels:
        for w in label_words[label]:
            df[w] = df.get(w, 0) + 1
    result = {}
    for label in unique_labels:
        counts = label_counts[label]
        total = label_totals[label]
        scores = {w: (c / total) * np.log(1 + n_topics / df.get(w, 1)) for w, c in counts.items()}
        result[label] = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))[:top_n]
    return result


def topics_summary(texts: list, labels, top_n: int = 10, stopwords: set = None,
                   language: str = "fr", stem: bool = False, embeddings=None) -> list:
    """Topic summary: for each topic (label != -1), its size, top c-TF-IDF words and
    the most representative documents: the closest to the centre of the topic, or
    the longest ones when no embeddings are given.
    Returns a list of dicts sorted by decreasing size:
    {topic, size, top_words: [(word, score)], representative_texts: [str]}
    """

    labels = np.asarray(labels)
    ctfidf = ctfidf_topics(texts, labels, top_n=top_n, stopwords=stopwords, language=language, stem=stem)
    if embeddings is not None:
        embeddings = np.asarray(embeddings, dtype=float)
        embeddings = embeddings / np.maximum(np.linalg.norm(embeddings, axis=1, keepdims=True), 1e-12)
    topics = []
    for label in sorted(set(labels.tolist())):
        if label == -1:
            continue
        idx = [i for i in range(len(texts)) if labels[i] == label]
        if embeddings is None:
            representative = sorted(idx, key=lambda i: -len(texts[i]))
        else:
            closeness = embeddings[idx] @ embeddings[idx].mean(axis=0)
            representative = [idx[j] for j in np.argsort(-closeness, kind="stable")]
        topics.append({
            "topic": int(label),
            "size": len(idx),
            "top_words": ctfidf.get(label, []),
            "representative_texts": [texts[i] for i in representative[:3]],
        })
    topics.sort(key=lambda t: (-t["size"], t["topic"]))
    return topics


def _number_by_size(labels) -> np.ndarray:
    """The same groups numbered from 0 by decreasing size; noise stays -1. """

    labels = np.asarray(labels)
    ids, sizes = np.unique(labels[labels != -1], return_counts=True)
    numbered = np.full(len(labels), -1, dtype=int)
    for number, k in enumerate(np.argsort(-sizes, kind="stable")):
        numbered[labels == ids[k]] = number
    return numbered


def bertopic_analysis(segments: list, model_name: str = DEFAULT_MODEL, n_clusters: int = None,
                      min_cluster_size: int = 5, top_n: int = 10, language: str = "fr",
                      stem: bool = False, custom_stopwords_path: str = None, seed: int = 42,
                      max_tokens: int = DEFAULT_MAX_TOKENS, cancel_check=None) -> dict:
    """Full BERTopic-style analysis of the corpus segments.

    Args:
        segments: list of segment dicts (irastats.corpus.build_segments)
        model_name: sentence-transformers model for the BERT embeddings
        n_clusters: number of topics (None = heuristic from min_cluster_size)
        min_cluster_size: minimum documents per topic
        top_n: number of top words per topic
        language: for the function words left out of the c-TF-IDF
        stem: apply light stemming in the c-TF-IDF
        custom_stopwords_path: optional editable stopwords file
        seed: random seed (deterministic clustering)
        max_tokens: embedding context in tokens (whole documents are not
            truncated at 128 tokens)
        cancel_check: optional callable returning True to abort (AnalysisCancelled)
    Returns:
        dict with model, n_docs, n_topics, noise count, topics (topics_summary),
        labels (per segment), n_long (texts longer than the model reads).
    """

    texts = [segment["text"] for segment in segments]
    if not texts:
        raise ValueError("No segments to analyze")
    embeddings = compute_embeddings(texts, model_name=model_name, max_tokens=max_tokens,
                                    cancel_check=cancel_check)
    if cancel_check is not None and cancel_check():
        raise AnalysisCancelled()
    labels = _number_by_size(cluster_embeddings(embeddings, n_clusters=n_clusters,
                                                min_cluster_size=min_cluster_size, seed=seed))
    # function words only: the general stopword lists also drop content words such as "trabajo"
    stopwords = load_function_words(language, custom_path=custom_stopwords_path)
    topics = topics_summary(texts, labels, top_n=top_n, stopwords=stopwords, language=language, stem=stem,
                            embeddings=embeddings)
    return {
        "model": model_name,
        "n_docs": len(texts),
        "n_topics": len(topics),
        "n_noise": int((labels == -1).sum()),
        "n_long": sum(len(text.split()) > MAX_WORDS_READ for text in texts),
        "topics": topics,
        "labels": labels.tolist(),
    }


def plot_topic_sizes(result: dict, figsize=(9, 5)):
    """Bar chart of the topic sizes (matplotlib Figure, no backend needed). """

    from matplotlib.figure import Figure
    from .cjk_fonts import matplotlib_cjk_font_context

    with matplotlib_cjk_font_context():
        fig = Figure(figsize=figsize)
        ax = fig.add_subplot(111)
        topics = result["topics"]
        if not topics:
            ax.set_title(_("BERTopic: no topics"))
            return fig
        names = [_("Topic") + f" {t['topic']}" for t in topics]
        sizes = [t["size"] for t in topics]
        ax.bar(names, sizes, color="#22a7f0", edgecolor="#115f9a")
        ax.set_ylabel(_("Documents"))
        ax.set_title(_("BERTopic: topic sizes") + f" ({result['n_topics']} " + _("topics") + ")")
        for i, s in enumerate(sizes):
            ax.annotate(str(s), (i, s), ha="center", va="bottom", fontsize=8)
        ax.tick_params(axis="x", rotation=45)
        fig.tight_layout()
    return fig


TOPIC_PALETTE = ["#e14b31", "#22a7f0", "#26CC00", "#ab3da9", "#FFA600", "#009C1A",
                 "#283593", "#c2185b", "#5d4037", "#00897b"]


def topic_by_variable(labels, segment_variables: list, variable: str):
    """Distribution of the topics across the modalities of a partition variable
    (code, case, document, file/case attribute) - the "topics x variable" cross.

    Args:
        labels: topic label per segment (from bertopic_analysis)
        segment_variables: variables dict of each segment
        variable: variable key ("code", "case", "document", "file:<name>", ...)
    Returns:
        (modalities, topic_ids, counts) with counts[i, j] = number of segments
        with modality i and topic j; noise (label -1) and empty modalities are
        excluded.
    """

    labels = np.asarray(labels)
    values = [str(v.get(variable, "")) for v in segment_variables]
    modalities = sorted({v for v in values if v != ""})
    topic_ids = sorted({int(l) for l in labels.tolist() if int(l) != -1})
    counts = np.zeros((len(modalities), len(topic_ids)), dtype=int)
    modality_index = {m: i for i, m in enumerate(modalities)}
    topic_index = {t: j for j, t in enumerate(topic_ids)}
    for value, label in zip(values, labels.tolist()):
        if value == "" or int(label) == -1:
            continue
        counts[modality_index[value], topic_index[int(label)]] += 1
    return modalities, topic_ids, counts


def plot_topic_distribution(modalities, topic_ids, counts, figsize=(10, 6), variable: str = ""):
    """Stacked bar chart of the topic distribution per modality of a variable,
    named in the title (matplotlib Figure, no backend needed). """

    from matplotlib import colormaps
    from matplotlib.figure import Figure
    from .cjk_fonts import matplotlib_cjk_font_context

    with matplotlib_cjk_font_context():
        fig = Figure(figsize=figsize)
        ax = fig.add_subplot(111)
        if not modalities:
            ax.set_title(_("Topic distribution: no variable"))
            return fig
        bottoms = np.zeros(len(modalities))
        palette = TOPIC_PALETTE if len(topic_ids) <= len(TOPIC_PALETTE) else colormaps["tab20"].colors
        names = [chart_label(modality) for modality in modalities]
        for j, topic in enumerate(topic_ids):
            ax.bar(names, counts[:, j], bottom=bottoms, label=_("Topic") + f" {topic}",
                   color=palette[j % len(palette)], edgecolor="white", linewidth=0.4)
            bottoms += counts[:, j]
        ax.set_ylabel(_("Documents"))
        ax.set_title(_("Topic distribution by variable") + (f": {chart_label(variable)}" if variable else ""))
        ax.legend(fontsize=7, loc="upper left", bbox_to_anchor=(1, 1))  # beside the bars, not over them
        ax.tick_params(axis="x", rotation=45)
        fig.tight_layout()
    return fig
