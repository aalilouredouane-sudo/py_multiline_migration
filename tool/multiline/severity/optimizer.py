"""Nelder-Mead minimiser: line-by-line port of the one used by R's optim().

The R tool calibrates the severities with optim(par, fn, control = list(abstol = 1e-10)),
whose default method is Nelder-Mead (R source: src/appl/optim.c, function nmmin, by
J.C. Nash). scipy's Nelder-Mead is a different variant (other initial simplex, other
moves, other stopping rule) and would not give the same parameters; this port does, so
the Python calibration can be compared with R value for value (tests CAL-0xx).

R defaults kept: reflection 1, contraction 0.5, expansion 2, relative tolerance
sqrt(machine epsilon), at most 500 function evaluations. A non-finite function value is
replaced by 1e35, as in R.
"""

import math
from dataclasses import dataclass

import numpy as np

BIG = 1.0e35
REL_TOL = math.sqrt(np.finfo(float).eps)   # R: control$reltol = sqrt(.Machine$double.eps)


class OptimisationError(ValueError):
    """The function cannot be evaluated at the starting point (R: optim stops with an error)."""


@dataclass(frozen=True)
class NelderMeadResult:
    x: np.ndarray        # best point found
    value: float         # function value there
    evaluations: int     # number of function evaluations (R: counts["function"])
    convergence: int     # 0 converged, 1 evaluation limit reached, 10 degenerate simplex (R codes)


def nelder_mead(function, start, abstol=-math.inf, reltol=REL_TOL, alpha=1.0, beta=0.5, gamma=2.0, maxit=500):
    """Minimise function(x) from start, exactly as R's nmmin.

    The R tool calls optim with abstol = 1e-10: the search stops as soon as the smallest
    value of the simplex is below it.
    """
    n = len(start)
    bvec = np.array(start, dtype=float)
    if maxit <= 0:
        return NelderMeadResult(bvec, float(function(bvec.copy())), 0, 0)

    f = float(function(bvec.copy()))
    if not math.isfinite(f):
        raise OptimisationError("function cannot be evaluated at initial parameters")

    # P: n + 1 rows (coordinates, then function value) x n + 2 columns (vertices, then centroid)
    n1, c = n + 1, n + 2
    p = np.zeros((n1, c))
    funcount = 1
    convtol = reltol * (abs(f) + reltol)
    p[n1 - 1, 0] = f
    p[:n, 0] = bvec
    lowest = 1          # L, 1-based as in R
    fail = 0

    step = 0.0
    for i in range(n):
        if 0.1 * abs(bvec[i]) > step:
            step = 0.1 * abs(bvec[i])
    if step == 0.0:
        step = 0.1
    size = 0.0
    for j in range(2, n1 + 1):
        p[:n, j - 1] = bvec
        trystep = step
        while p[j - 2, j - 1] == bvec[j - 2]:
            p[j - 2, j - 1] = bvec[j - 2] + trystep
            trystep *= 10
        size += trystep
    oldsize = size
    calcvert = True

    while True:
        if calcvert:
            for j in range(n1):
                if j + 1 != lowest:
                    bvec = p[:n, j].copy()
                    f = float(function(bvec.copy()))
                    if not math.isfinite(f):
                        f = BIG
                    funcount += 1
                    p[n1 - 1, j] = f
            calcvert = False

        vl = p[n1 - 1, lowest - 1]
        vh = vl
        highest = lowest
        for j in range(1, n1 + 1):
            if j != lowest:
                f = p[n1 - 1, j - 1]
                if f < vl:
                    lowest, vl = j, f
                if f > vh:
                    highest, vh = j, f

        if vh <= vl + convtol or vl <= abstol:
            break

        for i in range(n):
            temp = -p[i, highest - 1]
            for j in range(n1):
                temp += p[i, j]
            p[i, c - 1] = temp / n
        bvec = (1.0 + alpha) * p[:n, c - 1] - alpha * p[:n, highest - 1]
        f = float(function(bvec.copy()))
        if not math.isfinite(f):
            f = BIG
        funcount += 1
        vr = f
        if vr < vl:
            p[n1 - 1, c - 1] = f
            new = gamma * bvec + (1 - gamma) * p[:n, c - 1]
            p[:n, c - 1] = bvec
            bvec = new
            f = float(function(bvec.copy()))
            if not math.isfinite(f):
                f = BIG
            funcount += 1
            if f < vr:
                p[:n, highest - 1] = bvec
                p[n1 - 1, highest - 1] = f
            else:
                p[:n, highest - 1] = p[:n, c - 1]
                p[n1 - 1, highest - 1] = vr
        else:
            if vr < vh:
                p[:n, highest - 1] = bvec
                p[n1 - 1, highest - 1] = vr
            bvec = (1 - beta) * p[:n, highest - 1] + beta * p[:n, c - 1]
            f = float(function(bvec.copy()))
            if not math.isfinite(f):
                f = BIG
            funcount += 1
            if f < p[n1 - 1, highest - 1]:
                p[:n, highest - 1] = bvec
                p[n1 - 1, highest - 1] = f
            elif vr >= vh:
                calcvert = True
                size = 0.0
                for j in range(n1):
                    if j + 1 != lowest:
                        for i in range(n):
                            p[i, j] = beta * (p[i, j] - p[i, lowest - 1]) + p[i, lowest - 1]
                            size += abs(p[i, j] - p[i, lowest - 1])
                if size < oldsize:
                    oldsize = size
                else:
                    fail = 10
                    break
        if funcount > maxit:
            break

    if funcount > maxit:
        fail = 1
    return NelderMeadResult(p[:n, lowest - 1].copy(), float(p[n1 - 1, lowest - 1]), funcount, fail)
