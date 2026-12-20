"""TF-IDF similarity over masked paragraph text (SPEC §6.2, §16 2026-11-15).

Our own implementation: unigrams + bigrams of ``norm_masked`` tokens, terms stored as
64-bit BLAKE2b hashes, ``tf = 1 + ln(count)``, ``idf = ln((1 + N) / (1 + df)) + 1``,
L2-normalised rows. A term absent from the model gets ``default_idf`` (as if ``df = 0``)
and is never dropped: new paragraphs are made of unseen words.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import numpy.typing as npt
from scipy.sparse import csr_matrix

from filinglens.versions import IDF_VERSION

U64Array = npt.NDArray[np.uint64]
I64Array = npt.NDArray[np.int64]
F64Array = npt.NDArray[np.float64]

_BUFFER_LIMIT = 20_000_000


def terms(masked: str) -> list[str]:
    """Unigrams followed by bigrams of consecutive tokens."""
    toks = masked.split()
    return toks + [f"{a} {b}" for a, b in itertools.pairwise(toks)]


def term_hash(term: str) -> int:
    return int.from_bytes(hashlib.blake2b(term.encode("utf-8"), digest_size=8).digest(), "little")


def _doc_hashes(masked: str) -> tuple[U64Array, I64Array]:
    """Unique term hashes of one document (ascending) and their counts."""
    raw = np.array([term_hash(t) for t in terms(masked)], dtype=np.uint64)
    hashes, counts = np.unique(raw, return_counts=True)
    return hashes.astype(np.uint64), counts.astype(np.int64)


def _merge_counts(
    hashes: U64Array, counts: I64Array, buffer: list[U64Array]
) -> tuple[U64Array, I64Array]:
    """Fold a buffer of per-document unique hashes into the running ``(hashes, counts)``."""
    if not buffer:
        return hashes, counts
    buf_hashes, buf_counts = np.unique(np.concatenate(buffer), return_counts=True)
    all_hashes = np.concatenate([hashes, buf_hashes.astype(np.uint64)])
    all_counts = np.concatenate([counts, buf_counts.astype(np.int64)])
    merged, inverse = np.unique(all_hashes, return_inverse=True)
    # float64 holds integer counts exactly up to 2**53
    summed = np.bincount(inverse, weights=all_counts.astype(np.float64), minlength=merged.size)
    return merged.astype(np.uint64), np.rint(summed).astype(np.int64)


def _model_version(term_hashes: U64Array, idf: F64Array) -> str:
    digest = hashlib.sha256(term_hashes.tobytes() + idf.tobytes()).hexdigest()[:12]
    return f"{IDF_VERSION}:{digest}"


@dataclass(frozen=True, eq=False)
class TfidfModel:
    term_hashes: U64Array  # uint64, sorted ascending, unique
    idf: F64Array  # float64, same length
    n_docs: int
    default_idf: float  # math.log(1 + n_docs) + 1.0, the IDF of a term with df = 0
    version: str
    min_df: int = 2

    @classmethod
    def _build(cls, term_hashes: U64Array, idf: F64Array, n_docs: int, min_df: int) -> TfidfModel:
        term_hashes = np.ascontiguousarray(term_hashes, dtype=np.uint64)
        idf = np.ascontiguousarray(idf, dtype=np.float64)
        return cls(
            term_hashes=term_hashes,
            idf=idf,
            n_docs=n_docs,
            default_idf=math.log(1 + n_docs) + 1.0,
            version=_model_version(term_hashes, idf),
            min_df=min_df,
        )

    @classmethod
    def fit(
        cls,
        masked_texts: Iterable[str],
        *,
        min_df: int = 2,
        _buffer_limit: int = _BUFFER_LIMIT,
    ) -> TfidfModel:
        """Fit document frequencies over paragraphs (one document each)."""
        hashes: U64Array = np.empty(0, dtype=np.uint64)
        counts: I64Array = np.empty(0, dtype=np.int64)
        buffer: list[U64Array] = []
        buffered = 0
        n_docs = 0
        for text in masked_texts:
            n_docs += 1
            doc, _ = _doc_hashes(text)
            if doc.size:
                buffer.append(doc)
                buffered += doc.size
            if buffered > _buffer_limit:
                hashes, counts = _merge_counts(hashes, counts, buffer)
                buffer = []
                buffered = 0
        hashes, counts = _merge_counts(hashes, counts, buffer)
        keep = counts >= min_df
        kept_hashes = hashes[keep]
        df = counts[keep].astype(np.float64)
        idf = np.log((1.0 + n_docs) / (1.0 + df)) + 1.0
        return cls._build(kept_hashes, idf, n_docs, min_df)

    def save(self, path: Path) -> None:
        """Write the model with ``np.savez_compressed`` (NumPy appends ``.npz`` if missing)."""
        meta = json.dumps(
            {"n_docs": self.n_docs, "min_df": self.min_df, "version": self.version},
            sort_keys=True,
        )
        np.savez_compressed(path, term_hashes=self.term_hashes, idf=self.idf, meta=np.array(meta))

    @classmethod
    def load(cls, path: Path) -> TfidfModel:
        with np.load(path, allow_pickle=False) as data:
            term_hashes = np.asarray(data["term_hashes"], dtype=np.uint64)
            idf = np.asarray(data["idf"], dtype=np.float64)
            meta = json.loads(str(data["meta"]))
        model = cls._build(term_hashes, idf, int(meta["n_docs"]), int(meta["min_df"]))
        if model.version != meta["version"]:
            raise ValueError(
                f"IDF file {path} is inconsistent: stored version {meta['version']}, "
                f"content hashes to {model.version}"
            )
        return model

    def _idf_of(self, hashes: U64Array) -> F64Array:
        """IDF of each hash; a hash not in the model gets ``default_idf``."""
        if self.term_hashes.size == 0:
            return np.full(hashes.size, self.default_idf, dtype=np.float64)
        pos = np.searchsorted(self.term_hashes, hashes)
        clipped = np.minimum(pos, self.term_hashes.size - 1)
        found = (pos < self.term_hashes.size) & (self.term_hashes[clipped] == hashes)
        return np.where(found, self.idf[clipped], self.default_idf).astype(np.float64)

    def sim_matrix(self, old: Sequence[str], new: Sequence[str]) -> F64Array:
        """Cosine similarities, shape ``(len(old), len(new))``, clipped and rounded to 6 dp."""
        n_old, n_new = len(old), len(new)
        if n_old == 0 or n_new == 0:
            return np.zeros((n_old, n_new), dtype=np.float64)
        docs = [_doc_hashes(t) for t in [*old, *new]]
        lengths = np.array([h.size for h, _ in docs], dtype=np.int64)
        all_hashes = np.concatenate([h for h, _ in docs])
        all_counts = np.concatenate([c for _, c in docs])
        if all_hashes.size == 0:
            return np.zeros((n_old, n_new), dtype=np.float64)
        # one local column per hash that occurs; columns stay in ascending hash order, so
        # each row's terms are summed in the same order whatever else is in the call
        cols, inverse = np.unique(all_hashes, return_inverse=True)
        idf_cols = self._idf_of(cols.astype(np.uint64))
        data = (1.0 + np.log(all_counts.astype(np.float64))) * idf_cols[inverse]
        rows = np.repeat(np.arange(lengths.size), lengths)
        norms = np.sqrt(np.bincount(rows, weights=data * data, minlength=lengths.size))
        data = data / norms[rows]  # every row with a term has a positive norm (idf >= 1)
        indptr = np.concatenate([[0], np.cumsum(lengths)])
        split = int(indptr[n_old])
        xa = csr_matrix(
            (data[:split], inverse[:split], indptr[: n_old + 1]), shape=(n_old, cols.size)
        )
        xb = csr_matrix(
            (data[split:], inverse[split:], indptr[n_old:] - split), shape=(n_new, cols.size)
        )
        product = np.asarray((xa @ xb.T).toarray(), dtype=np.float64)
        return np.round(np.clip(product, 0.0, 1.0), 6)
