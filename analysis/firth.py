"""Firth penalized logistic regression (Firth 1993; Heinze & Schemper 2002) with profile-likelihood CIs."""
import numpy as np
from scipy.optimize import brentq
from scipy.stats import chi2

CRIT = chi2.ppf(0.95, 1)

def _pll(X, y, b):
    eta = X @ b
    p = 1 / (1 + np.exp(-eta))
    w = p * (1 - p)
    ll = np.sum(y * eta - np.logaddexp(0, eta))
    sign, logdet = np.linalg.slogdet(X.T @ (X * w[:, None]))
    return ll + 0.5 * logdet, p, w

def _fit(X, y, b0=None, fixed=None, max_iter=200, tol=1e-8):
    """fixed = (j, value): fix coefficient j and maximize the penalized likelihood over the rest."""
    n, k = X.shape
    b = np.zeros(k) if b0 is None else b0.copy()
    free = np.ones(k, bool)
    if fixed is not None:
        b[fixed[0]] = fixed[1]
        free[fixed[0]] = False
    cur, p, w = _pll(X, y, b)
    for _ in range(max_iter):
        info = X.T @ (X * w[:, None])
        inv = np.linalg.inv(info)
        h = ((X @ inv) * X).sum(axis=1) * w
        u = X.T @ (y - p + h * (0.5 - p))
        step = np.zeros(k)
        step[free] = np.linalg.solve(info[np.ix_(free, free)], u[free])
        step = np.clip(step, -5, 5)
        for _ in range(30):
            nb = b + step
            new, np_, nw = _pll(X, y, nb)
            if new >= cur - 1e-10:
                break
            step /= 2
        diff = np.max(np.abs(nb - b))
        b, cur, p, w = nb, new, np_, nw
        if diff < tol:
            break
    return b, cur

def firth(X, y, names):
    """-> {name: (OR, CI low, CI high, p)} and the fitted probabilities."""
    X, y = np.asarray(X, float), np.asarray(y, float)
    b, lmax = _fit(X, y)
    info = X.T @ (X * _pll(X, y, b)[2][:, None])
    se = np.sqrt(np.diag(np.linalg.inv(info)))
    out = {}
    for j, nm in enumerate(names):
        prof = lambda v: 2 * (lmax - _fit(X, y, b, fixed=(j, v))[1]) - CRIT
        bounds = []
        for sgn in (-1, 1):
            step = max(se[j], 0.1)
            lo, hi = b[j], b[j] + sgn * step
            k = 0
            while prof(hi) < 0 and k < 30:
                lo, hi = hi, hi + sgn * step * 2 ** k
                k += 1
            bounds.append(brentq(prof, *sorted((lo, hi)), xtol=1e-6) if k < 30 else sgn * np.inf)
        stat = 2 * (lmax - _fit(X, y, b, fixed=(j, 0.0))[1])
        out[nm] = (np.exp(b[j]), np.exp(bounds[0]), np.exp(bounds[1]), chi2.sf(max(stat, 0), 1))
    prob = 1 / (1 + np.exp(-(X @ b)))
    return out, prob
