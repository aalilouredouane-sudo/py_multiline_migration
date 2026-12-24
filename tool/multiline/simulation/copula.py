"""Gaussian copula: factor of the correlation matrix of the LoBs."""

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class CopulaFactor:
    factor: np.ndarray        # lower triangular (or eigen) factor of the reduced matrix
    columns: np.ndarray       # for each LoB, the column of the reduced matrix it uses
    method: str               # "Cholesky" or "eigenvalues"


def copula_factor(correlation):
    """Factor of the correlation matrix used to correlate the normal variates.

    As R (reduce_correlation_matrix), LoBs correlated at exactly 1 share one variate and
    the matrix of the remaining LoBs is factorised by Cholesky. A positive semi-definite
    matrix that is still singular is factorised through its eigenvalues (R stops), the
    rows being rescaled so that every variate keeps a unit variance.
    """
    values = np.asarray(correlation, dtype=float)
    values = (values + values.T) / 2.0
    size = len(values)
    root = list(range(size))

    def find(index):
        while root[index] != index:
            index = root[index]
        return index

    for j in range(size):
        for i in range(j):
            if values[i, j] == 1.0:
                root[find(j)] = find(i)
    roots = sorted({find(index) for index in range(size)})
    columns = np.array([roots.index(find(index)) for index in range(size)])
    reduced = values[np.ix_(roots, roots)]
    try:
        return CopulaFactor(np.linalg.cholesky(reduced), columns, "Cholesky")
    except np.linalg.LinAlgError:
        eigenvalues, vectors = np.linalg.eigh(reduced)
        factor = vectors * np.sqrt(np.clip(eigenvalues, 0.0, None))
        factor /= np.linalg.norm(factor, axis=1, keepdims=True)
        return CopulaFactor(factor, columns, "eigenvalues")
