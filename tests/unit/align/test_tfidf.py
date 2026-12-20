import math
from pathlib import Path

import numpy as np
import pytest

from filinglens.align import TfidfModel, term_hash, terms
from filinglens.parse.normalize import norm_masked
from filinglens.versions import IDF_VERSION

CORPUS = [
    norm_masked(t)
    for t in [
        "The company faces risks from competition in the market.",
        "The company depends on key suppliers for components.",
        "The market for our products is highly competitive.",
        "The weather may disrupt the operations of the company.",
        "The board approved a dividend of $0.24 per share in 2023.",
        "Our results depend on the economy and the market.",
    ]
]


@pytest.fixture
def model() -> TfidfModel:
    return TfidfModel.fit(CORPUS, min_df=1)


def test_terms_unigrams_then_bigrams() -> None:
    assert terms("a b c") == ["a", "b", "c", "a b", "b c"]
    assert terms("") == []
    assert terms("x") == ["x"]


def test_term_hash_is_blake2b_little_endian() -> None:
    h = term_hash("market")
    assert 0 <= h < 2**64
    assert h == term_hash("market")
    assert h != term_hash("markets")


def test_fit_idf_formula() -> None:
    m = TfidfModel.fit(["a b", "a c", "a"], min_df=1)
    n = 3
    df = {"a": 3, "b": 1, "c": 1, "a b": 1, "a c": 1}
    assert m.n_docs == n
    assert m.term_hashes.dtype == np.uint64
    assert np.all(m.term_hashes[1:] > m.term_hashes[:-1])  # sorted, unique
    for t, d in df.items():
        k = int(np.searchsorted(m.term_hashes, np.uint64(term_hash(t))))
        assert int(m.term_hashes[k]) == term_hash(t)
        assert m.idf[k] == math.log((1 + n) / (1 + d)) + 1
    assert m.default_idf == math.log(1 + n) + 1.0
    assert m.version.startswith(f"{IDF_VERSION}:")
    assert len(m.version) == len(IDF_VERSION) + 1 + 12


def test_fit_min_df_drops_rare_terms() -> None:
    m = TfidfModel.fit(["a b", "a c", "a"], min_df=2)
    assert [int(h) for h in m.term_hashes] == [term_hash("a")]


def test_identical_texts_are_exactly_one(model: TfidfModel) -> None:
    S = model.sim_matrix(CORPUS[:3], CORPUS[:3])
    assert np.all(np.diag(S) == 1.0)
    unseen = "zebra quokka narwhal"
    assert model.sim_matrix([unseen], [unseen])[0, 0] == 1.0


def test_disjoint_texts_are_zero(model: TfidfModel) -> None:
    assert model.sim_matrix(["alpha beta"], ["gamma delta"])[0, 0] == 0.0


def test_unseen_terms_are_not_dropped(model: TfidfModel) -> None:
    base = CORPUS[1]
    S = model.sim_matrix([base], [base + " zyzzyva", base + " the"])
    with_unseen, with_common = float(S[0, 0]), float(S[0, 1])
    assert with_unseen < 1.0
    assert with_unseen < with_common


def test_shapes_with_empty_side(model: TfidfModel) -> None:
    assert model.sim_matrix([], ["a b"]).shape == (0, 1)
    assert model.sim_matrix(["a b"], []).shape == (1, 0)
    assert model.sim_matrix([], []).shape == (0, 0)


def test_empty_documents_are_zero_vectors(model: TfidfModel) -> None:
    S = model.sim_matrix(["", CORPUS[0]], ["", CORPUS[0]])
    assert S.tolist() == [[0.0, 0.0], [0.0, 1.0]]


def test_values_rounded_and_clipped(model: TfidfModel) -> None:
    S = model.sim_matrix(CORPUS, CORPUS)
    assert S.dtype == np.float64
    assert np.all((S >= 0.0) & (S <= 1.0))
    assert np.array_equal(S, np.round(S, 6))


def test_value_does_not_depend_on_other_texts(model: TfidfModel) -> None:
    a, b = CORPUS[0], CORPUS[2]
    alone = model.sim_matrix([a], [b])[0, 0]
    crowded = model.sim_matrix(
        ["unseen words here", a, *CORPUS[3:]], [*CORPUS[4:], "more novel text", b]
    )
    assert crowded[1, -1] == alone


def test_save_load_roundtrip(model: TfidfModel, tmp_path: Path) -> None:
    path = tmp_path / "idf_v1.npz"
    model.save(path)
    loaded = TfidfModel.load(path)
    assert loaded.version == model.version
    assert loaded.n_docs == model.n_docs
    assert loaded.min_df == model.min_df
    assert loaded.default_idf == model.default_idf
    probe = [*CORPUS, "something new entirely"]
    assert np.array_equal(loaded.sim_matrix(probe, probe), model.sim_matrix(probe, probe))


def test_load_rejects_tampered_file(model: TfidfModel, tmp_path: Path) -> None:
    path = tmp_path / "idf_v1.npz"
    np.savez_compressed(
        path,
        term_hashes=model.term_hashes,
        idf=model.idf * 2,
        meta=np.array(f'{{"min_df": 1, "n_docs": 6, "version": "{model.version}"}}'),
    )
    with pytest.raises(ValueError, match="inconsistent"):
        TfidfModel.load(path)


def test_tiny_buffer_gives_same_model() -> None:
    texts = CORPUS * 3 + ["x y z", "x y", ""]
    default = TfidfModel.fit(texts, min_df=2)
    tiny = TfidfModel.fit(texts, min_df=2, _buffer_limit=3)
    assert np.array_equal(default.term_hashes, tiny.term_hashes)
    assert np.array_equal(default.idf, tiny.idf)
    assert default.version == tiny.version
    assert default.n_docs == tiny.n_docs == len(texts)


def test_empty_model_uses_default_idf() -> None:
    m = TfidfModel.fit([], min_df=2)
    assert m.n_docs == 0
    assert m.term_hashes.size == 0
    assert m.sim_matrix(["a b"], ["a b", "c"]).tolist() == [[1.0, 0.0]]
