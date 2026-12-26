#!/usr/bin/env python3
"""Shared I/O, parsing and stdlib-first statistical primitives."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import re
import sqlite3
import unicodedata
from decimal import Decimal, InvalidOperation
from pathlib import Path

POLICY_PATH = Path(__file__).resolve().parent.parent / "assets" / "policy.json"


def load_policy(path=None):
    p = Path(path) if path else POLICY_PATH
    return json.loads(p.read_text(encoding="utf-8"))


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except Exception:
        return default


def dump_json(path, obj, indent=2):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    clean = sanitize(obj)
    p.write_text(json.dumps(clean, ensure_ascii=False, indent=indent, sort_keys=True,
                            allow_nan=False) + "\n", encoding="utf-8")
    return clean


def sanitize(obj):
    """Make structures strictly JSON-valid (no NaN/Inf, no numpy/Decimal scalars)."""
    if obj is None or isinstance(obj, (str, bool, int)):
        return obj
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, Decimal):
        try:
            f = float(obj)
            return f if math.isfinite(f) else None
        except Exception:
            return str(obj)
    if hasattr(obj, "item"):  # numpy scalar
        try:
            return sanitize(obj.item())
        except Exception:
            return str(obj)
    if isinstance(obj, dict):
        return {str(k): sanitize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [sanitize(v) for v in obj]
    return str(obj)


def write_csv(path, headers, rows):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, quoting=csv.QUOTE_MINIMAL)
        w.writerow(headers)
        for r in rows:
            w.writerow(["" if v is None else str(v) for v in r])


def read_csv_text(text, delimiter=","):
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    rows = [r for r in reader]
    if not rows:
        return [], []
    headers = [h.strip() for h in rows[0]]
    if headers:
        headers[0] = headers[0].lstrip("\ufeff")
    body = []
    for r in rows[1:]:
        if not any(c.strip() for c in r):
            continue
        body.append([("" if c is None else c) for c in r] + [""] * max(0, len(headers) - len(r)))
    return headers, body


def _score_decoded(text, enc):
    if "\x00" in text:
        return -1e6
    n = max(1, len(text))
    bad = text.count("\ufffd")
    ctrl = sum(1 for ch in text if ord(ch) < 32 and ch not in "\r\n\t")
    cjk = sum(1 for ch in text if "\u3400" <= ch <= "\u9fff" or "\u3000" <= ch <= "\u303f")
    accents = sum(1 for ch in text if "\u00c0" <= ch <= "\u024f" or ch in "µμg°℃±×–—“”’")
    printable = sum(1 for ch in text if ch.isprintable() or ch in "\r\n\t")
    score = 100.0 * printable / n - 200.0 * bad / n - 50.0 * ctrl / n
    score += min(10.0, 3.0 * cjk / n * 100) + min(5.0, 2.0 * accents / n * 100)
    if enc in ("cp1252", "latin-1") and cjk > 0:
        score -= 15.0
    return round(score, 3)


def detect_encoding(raw: bytes, policy=None):
    pol = policy or load_policy()
    cands = list(pol.get("encoding_candidates", ["utf-8-sig", "utf-8", "gb18030", "big5", "cp1252", "latin-1"]))
    for bom, enc in [(b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe\x00\x00", "utf-32"),
                     (b"\x00\x00\xfe\xff", "utf-32"), (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16")]:
        if raw.startswith(bom):
            return {"encoding": enc, "score": 100.0, "method": "bom", "candidates": {enc: 100.0}}
    scores = {}
    for enc in cands:
        try:
            scores[enc] = _score_decoded(raw.decode(enc), enc)
        except Exception:
            continue
    if not scores:
        return {"encoding": None, "score": -1e6, "method": "failed", "uncertain": True, "candidates": {}}
    best = max(scores, key=lambda k: (scores[k], -cands.index(k) if k in cands else 0))
    return {"encoding": best, "score": scores[best], "method": "scored",
            "uncertain": scores[best] < 80.0, "candidates": scores}


def detect_delimiter(text, policy=None):
    pol = policy or load_policy()
    cands = list(pol.get("delimiter_candidates", [",", "\t", ";", "|"]))
    sample = "\n".join(text.splitlines()[:30])
    scores = {}
    for sep in cands:
        try:
            rows = [r for r in csv.reader(io.StringIO(sample, newline=""), delimiter=sep) if r]
        except Exception:
            continue
        if len(rows) < 2:
            continue
        widths = [len(r) for r in rows]
        modal = max(set(widths), key=widths.count)
        scores[sep] = round(widths.count(modal) / len(widths) * 100 + min(10, modal) - (0 if modal > 1 else 100), 2)
    if not scores:
        return {"delimiter": ",", "scores": {}, "uncertain": True}
    best = max(scores, key=lambda k: (scores[k], -cands.index(k) if k in cands else 0))
    return {"delimiter": best, "scores": scores, "uncertain": scores[best] < 70}


def repair_mojibake(s, policy=None):
    pol = policy or load_policy()
    markers = pol.get("mojibake_markers", ["Ã", "Â", "â€", "ï¿½"])
    if not isinstance(s, str) or not any(m in s for m in markers):
        return s, False, ""
    cands = []
    for src in ("cp1252", "latin-1"):
        try:
            b = s.encode(src)
        except Exception:
            continue
        for dst in ("utf-8", "gb18030"):
            try:
                dec = b.decode(dst)
            except Exception:
                continue
            if dec == s:
                continue
            bm, am = sum(s.count(m) for m in markers), sum(dec.count(m) for m in markers)
            cjk = sum(1 for ch in dec if "\u4e00" <= ch <= "\u9fff")
            acc = sum(1 for ch in dec if "\u00c0" <= ch <= "\u024f" or ch in "µμg°℃±×–—“”’")
            good = (am < bm) and (acc > 0 or cjk >= 2 or am == 0)
            if dst == "gb18030" and cjk < 2:
                good = False
            if good:
                cands.append((100 * (bm - am) + 2 * acc + 3 * cjk, dec, "%s->%s" % (src, dst)))
    if not cands:
        return s, False, "mojibake_uncertain"
    cands.sort(key=lambda x: -x[0])
    return cands[0][1], True, cands[0][2]


def normalize_text(s, policy=None):
    pol = policy or load_policy()
    if not isinstance(s, str):
        return s, False, ""
    orig = s
    ev = ""
    s, moj, mev = repair_mojibake(s, pol)
    if moj:
        ev = mev
    for ch in pol.get("zero_width_chars", []):
        if ch in s:
            s = s.replace(ch, "")
            ev = (ev + ";zero_width") if ev else "zero_width"
    for ch in pol.get("space_chars", []):
        if ch in s:
            s = s.replace(ch, " ")
            ev = (ev + ";space_norm") if ev else "space_norm"
    s2 = s.strip()
    if s2 != s:
        s = s2
        ev = (ev + ";trim") if ev else "trim"
    return s, s != orig, ev


def normalize_key(s, policy=None):
    pol = policy or load_policy()
    t = str(s or "")
    for ch in pol.get("zero_width_chars", []):
        t = t.replace(ch, "")
    for ch in pol.get("space_chars", []):
        t = t.replace(ch, " ")
    t = unicodedata.normalize("NFKC", t).strip().casefold()
    return re.sub(r"\s+", " ", t)


FULLWIDTH = {chr(0xFF10 + i): str(i) for i in range(10)}
FULLWIDTH.update({"－": "-", "＋": "+", "．": ".", "，": ",", "％": "%", "Ｅ": "E", "ｅ": "e"})


def parse_number(s):
    """Return (float|None, flag). Never converts missing sentinels into 0."""
    if s is None:
        return None, "empty"
    t = str(s).strip()
    if not t:
        return None, "empty"
    for k, v in FULLWIDTH.items():
        t = t.replace(k, v)
    t = t.replace("\u2212", "-")
    pct = False
    if "%" in t:
        pct = True
        t = t.replace("%", "").strip()
    if "," in t:
        if re.fullmatch(r"[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?", t):
            t = t.replace(",", "")
        elif re.fullmatch(r"[+-]?\d+,\d{1,2}", t):
            t = t.replace(",", ".")
        else:
            return None, "parse_error"
    try:
        d = Decimal(t)
    except (InvalidOperation, ValueError):
        return None, "parse_error"
    if not d.is_finite():
        return None, "parse_error"
    f = float(d / Decimal(100)) if pct else float(d)
    return (f if math.isfinite(f) else None), ("" if math.isfinite(f) else "overflow")


def quantile(vals, q):
    """R-7 linear interpolation quantile on sorted finite nums."""
    v = sorted(x for x in vals if x is not None and math.isfinite(x))
    if not v:
        return None
    pos = (len(v) - 1) * float(q)
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(v) - 1)
    return v[lo] * (1 - (pos - lo)) + v[hi] * (pos - lo)


def mean(vals):
    v = [x for x in vals if x is not None and math.isfinite(x)]
    return sum(v) / len(v) if v else None


def sd(vals, ddof=1):
    v = [x for x in vals if x is not None and math.isfinite(x)]
    n = len(v)
    if n <= ddof:
        return None
    m = sum(v) / n
    var = sum((x - m) ** 2 for x in v) / (n - ddof)
    return math.sqrt(max(0.0, var))


# ------------------------------------------------------- special functions

def betacf(a, b, x):
    MAXIT, EPS, FPMIN = 300, 3.0e-14, 1.0e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < FPMIN:
        d = FPMIN
    d = 1.0 / d
    h = d
    for m in range(1, MAXIT + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < EPS:
            break
    return h


def betai(a, b, x):
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    bt = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
                  + a * math.log(x) + b * math.log(1.0 - x))
    if x < (a + 1.0) / (a + b + 2.0):
        return max(0.0, min(1.0, bt * betacf(a, b, x) / a))
    return max(0.0, min(1.0, 1.0 - bt * betacf(b, a, 1.0 - x) / b))


def gammq(a, x):
    """Regularized upper incomplete gamma Q(a,x)."""
    if x <= 0:
        return 1.0
    if x < a + 1.0:
        ap, s, delta = a, 1.0 / a, 1.0 / a
        for _ in range(500):
            ap += 1.0
            delta *= x / ap
            s += delta
            if abs(delta) < abs(s) * 3.0e-14:
                break
        return max(0.0, min(1.0, 1.0 - s * math.exp(-x + a * math.log(x) - math.lgamma(a))))
    b, c, d = x + 1.0 - a, 1.0 / 1.0e-300, 1.0 / (x + 1.0 - a)
    h = d
    for i in range(1, 500):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < 1.0e-300:
            d = 1.0e-300
        c = b + an / c
        if abs(c) < 1.0e-300:
            c = 1.0e-300
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 3.0e-14:
            break
    return max(0.0, min(1.0, math.exp(-x + a * math.log(x) - math.lgamma(a)) * h))


def t_p_two(t, df):
    if df <= 0 or not math.isfinite(t):
        return None
    return betai(df / 2.0, 0.5, df / (df + t * t))


def f_p_right(f, df1, df2):
    if df1 <= 0 or df2 <= 0 or not math.isfinite(f) or f < 0:
        return None
    return betai(df2 / 2.0, df1 / 2.0, df2 / (df2 + df1 * f))


def chi2_p_right(x, df):
    if df <= 0 or not math.isfinite(x) or x < 0:
        return None
    return gammq(df / 2.0, x / 2.0)


def norm_p_two(z):
    if not math.isfinite(z):
        return None
    return max(0.0, min(1.0, math.erfc(abs(z) / math.sqrt(2.0))))


def _moments(v):
    n = len(v)
    m = mean(v)
    if m is None or n < 3:
        return None
    mu2 = sum((x - m) ** 2 for x in v) / n
    if mu2 <= 0:
        return None
    s = math.sqrt(mu2)
    mu3 = sum((x - m) ** 3 for x in v) / n / (s ** 3)
    mu4 = sum((x - m) ** 4 for x in v) / n / (mu2 ** 2)
    return n, mu3, mu4


def dagostino_k2(v):
    mm = _moments(v)
    if mm is None:
        return None, None
    n, g1, g2 = mm
    if n < 20:
        # Small samples: beta-corrected skew/kurtosis approximation (D'Agostino 1970)
        y = g1 * math.sqrt((n + 1) * (n + 3) / (6.0 * (n - 2))) if n > 2 else 0.0
        beta2 = 3.0 * (n - 1) / (n + 1)
        A = 6.0 + 8.0 / n * (6.0 / n + 3.0)
        term = (y * y - 1.0) * (n - 2) / A
        p_skew = norm_p_two(math.sqrt(max(0.0, term)) / math.sqrt(2.0)) if term >= 0 else 1.0
        p_kurt = 1.0  # kurtosis test unreliable for n<20
        k2 = -2.0 * math.log(max(1e-300, p_skew * p_kurt))
        return k2, chi2_p_right(k2, 2)
    # D'Agostino-Pearson K^2 (n>=20)
    delta = 1.0 / math.sqrt(math.log10(n))
    Y = g1 * math.sqrt((n + 1) * (n + 3) / (6.0 * (n - 2)))
    beta1 = 3.0 * (n - 1) / (n + 1)
    W2 = -1.0 + math.sqrt(2.0 * (beta1 - 1.0))
    Y -= 3.0 / math.sqrt(n)
    Z1 = (Y / math.sqrt(math.log(W2))) if W2 > 1 else 0.0
    a = 6.0 + 8.0 / delta * (2.0 / delta + 3.0)
    Z2 = ((1.0 - 2.0 / (9.0 * n)) - ((1.0 - 2.0 / n) ** (n / 3.0)) ** 3) / math.sqrt(2.0 / (9.0 * n)) if n > 2 else 0.0
    # Use sample excess kurtosis standard normal approximation
    se_g2 = math.sqrt(24.0 / n)
    Z2 = (g2 - 0.0) / se_g2 if se_g2 > 0 else 0.0
    k2 = Z1 ** 2 + min(Z2 ** 2, 1e6)
    return k2, chi2_p_right(k2, 2)


def normality_test(v):
    v = [x for x in v if x is not None and math.isfinite(x)]
    n = len(v)
    if n < 3 or sd(v) == 0:
        return {"method": "not_applicable", "n": n, "statistic": None, "p_value": None,
                "reason": "insufficient_n" if n < 3 else "zero_variance"}
    try:
        import scipy.stats as st
        W, p = st.shapiro(v)
        return {"method": "shapiro_wilk", "backend": "scipy", "n": n,
                "statistic": float(W), "p_value": float(p)}
    except Exception:
        k2, p = dagostino_k2(v)
        return {"method": "dagostino_k2", "backend": "stdlib", "n": n,
                "statistic": k2, "p_value": p}


def levene_test(groups):
    gs = [[x for x in g if x is not None and math.isfinite(x)] for g in groups]
    gs = [g for g in gs if len(g) >= 2]
    if len(gs) < 2:
        return {"method": "levene_brown_forsythe", "statistic": None, "p_value": None,
                "reason": "insufficient_groups"}
    centered = []
    for g in gs:
        med = quantile(g, 0.5)
        centered.append([abs(x - med) for x in g])
    res = anova_one_way(centered)
    return {"method": "levene_brown_forsythe", "statistic": res.get("F"),
            "df1": res.get("df1"), "df2": res.get("df2"), "p_value": res.get("p_value"),
            "backend": res.get("backend"), "reason": res.get("reason")}


def welch_t(a, b):
    a = [x for x in a if x is not None and math.isfinite(x)]
    b = [x for x in b if x is not None and math.isfinite(x)]
    na, nb = len(a), len(b)
    if na < 2 or nb < 2:
        return {"statistic": None, "p_value": None, "reason": "insufficient_n"}
    va, vb = sd(a) ** 2, sd(b) ** 2
    se2 = va / na + vb / nb
    if se2 <= 0:
        return {"statistic": None, "p_value": None, "reason": "zero_variance"}
    t = (mean(a) - mean(b)) / math.sqrt(se2)
    df = se2 ** 2 / ((va / na) ** 2 / (na - 1) + (vb / nb) ** 2 / (nb - 1)) if (va > 0 or vb > 0) else na + nb - 2
    sp = math.sqrt(((na - 1) * va + (nb - 1) * vb) / (na + nb - 2)) if na + nb > 2 else None
    d = (mean(a) - mean(b)) / sp if sp and sp > 0 else None
    return {"statistic": t, "df": df, "p_value": t_p_two(t, df), "cohens_d": d,
            "mean_diff": mean(a) - mean(b), "backend": "stdlib"}


def anova_one_way(groups):
    gs = [[x for x in g if x is not None and math.isfinite(x)] for g in groups]
    gs = [g for g in gs if len(g) > 0]
    k, N = len(gs), sum(len(g) for g in gs)
    if k < 2 or N <= k:
        return {"statistic": None, "p_value": None, "reason": "insufficient_n"}
    grand = mean([x for g in gs for x in g])
    ssb = sum(len(g) * (mean(g) - grand) ** 2 for g in gs)
    ssw = sum(sum((x - mean(g)) ** 2 for x in g) for g in gs)
    df1, df2 = k - 1, N - k
    if df2 <= 0:
        return {"statistic": None, "p_value": None, "reason": "insufficient_df"}
    msb, msw = ssb / df1, ssw / df2
    if msw <= 0:
        return {"statistic": None, "p_value": None, "reason": "zero_within_variance"}
    F = msb / msw
    eta2 = ssb / (ssb + ssw) if (ssb + ssw) > 0 else None
    return {"statistic": F, "F": F, "df1": df1, "df2": df2,
            "p_value": f_p_right(F, df1, df2), "eta_squared": eta2, "backend": "stdlib"}


def _ranks(vals):
    order = sorted(range(len(vals)), key=lambda i: vals[i])
    r = [0.0] * len(vals)
    ties, i = 0.0, 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and vals[order[j + 1]] == vals[order[i]]:
            j += 1
        avg = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            r[order[k]] = avg
        if j > i:
            ties += (j - i + 1) ** 3 - (j - i + 1)
        i = j + 1
    return r, ties


def kruskal_wallis(groups):
    labeled = [(g, [x for x in g if x is not None and math.isfinite(x)]) for g in groups]
    labeled = [(i, g) for i, g in enumerate(labeled) if len(g[1]) > 0]
    k = len(labeled)
    N = sum(len(g) for _, g in labeled)
    if k < 2 or N < k:
        return {"statistic": None, "p_value": None, "reason": "insufficient_n"}
    allv = [x for _, g in labeled for x in g]
    ranks, ties = _ranks(allv)
    off, rank_sums = 0, {}
    for gi, g in labeled:
        rank_sums[gi] = sum(ranks[off:off + len(g)])
        off += len(g)
    H = 12.0 / (N * (N + 1)) * sum((rank_sums[gi] ** 2) / len(g) for gi, g in labeled) - 3.0 * (N + 1)
    denom = 1.0 - ties / (N ** 3 - N) if (N ** 3 - N) > 0 else 1.0
    if denom > 0:
        H /= denom
    eps2 = (H - k + 1) / (N - k) if N > k else None
    return {"statistic": H, "H": H, "df": k - 1, "p_value": chi2_p_right(max(0.0, H), k - 1),
            "epsilon_squared": max(0.0, eps2) if eps2 is not None else None, "backend": "stdlib"}


def mann_whitney_u(a, b):
    a = [x for x in a if x is not None and math.isfinite(x)]
    b = [x for x in b if x is not None and math.isfinite(x)]
    na, nb = len(a), len(b)
    if na < 1 or nb < 1:
        return {"statistic": None, "p_value": None, "reason": "insufficient_n"}
    ranks, ties = _ranks(a + b)
    R1 = sum(ranks[:na])
    U1 = R1 - na * (na + 1) / 2.0
    U = min(U1, na * nb - U1)
    N = na + nb
    mu, var = na * nb / 2.0, na * nb / 12.0 * ((N + 1) - ties / (N * (N - 1)))
    if var <= 0:
        return {"statistic": U, "p_value": None, "reason": "zero_variance"}
    z = (U - mu) / math.sqrt(var)
    rbc = 2.0 * U / (na * nb) - 1.0
    return {"statistic": U, "z": z, "p_value": norm_p_two(z),
            "rank_biserial": rbc, "backend": "stdlib"}


def pearson(x, y):
    pairs = [(a, b) for a, b in zip(x, y)
             if a is not None and b is not None and math.isfinite(a) and math.isfinite(b)]
    n = len(pairs)
    if n < 3:
        return {"r": None, "p_value": None, "n": n, "reason": "insufficient_n"}
    xs, ys = [p[0] for p in pairs], [p[1] for p in pairs]
    sx, sy = sd(xs), sd(ys)
    if not sx or not sy:
        return {"r": None, "p_value": None, "n": n, "reason": "zero_variance"}
    mx, my = mean(xs), mean(ys)
    r = sum((a - mx) * (b - my) for a, b in pairs) / ((n - 1) * sx * sy)
    r = max(-1.0, min(1.0, r))
    if abs(r) >= 1.0:
        return {"r": r, "t": None, "df": n - 2, "p_value": 0.0, "n": n, "backend": "stdlib"}
    t = r * math.sqrt((n - 2) / (1.0 - r * r))
    return {"r": r, "t": t, "df": n - 2, "p_value": t_p_two(t, n - 2), "n": n, "backend": "stdlib"}


def spearman(x, y):
    pairs = [(a, b) for a, b in zip(x, y)
             if a is not None and b is not None and math.isfinite(a) and math.isfinite(b)]
    if len(pairs) < 3:
        return {"rho": None, "p_value": None, "n": len(pairs), "reason": "insufficient_n"}
    rx, _ = _ranks([p[0] for p in pairs])
    ry, _ = _ranks([p[1] for p in pairs])
    res = pearson(rx, ry)
    return {"rho": res.get("r"), "p_value": res.get("p_value"), "n": len(pairs),
            "reason": res.get("reason"), "backend": "stdlib"}


def holm_adjust(pvals):
    m = len(pvals)
    items = sorted(enumerate(pvals), key=lambda kv: (kv[1] is None, kv[1] if kv[1] is not None else 2.0))
    adj = [None] * m
    running = 0.0
    for rank, (idx, p) in enumerate(items):
        if p is None:
            adj[idx] = None
            continue
        val = min(1.0, (m - rank) * p)
        running = max(running, val)
        adj[idx] = running
    return adj


def ols_regression(X, y):
    """X includes intercept column; correlation-scaled Gauss-Jordan OLS."""
    pairs = [(row, yy) for row, yy in zip(X, y)
             if yy is not None and math.isfinite(yy) and all(v is not None and math.isfinite(v) for v in row)]
    n, k = len(pairs), (len(pairs[0][0]) if pairs else 0)
    if n <= k:
        return {"error": "insufficient_n", "n": n, "k": k}
    M = [[sum(row[i] * row[j] for row, _ in pairs) for j in range(k)] for i in range(k)]
    xy = [sum(row[i] * yy for row, yy in pairs) for i in range(k)]
    d = [math.sqrt(max(1e-300, M[i][i])) for i in range(k)]
    # Scaled normal matrix M_scaled = D^-1 M D^-1 (unit diagonal, well-conditioned)
    A = [[M[i][j] / (d[i] * d[j]) for j in range(k)] + [1.0 if i == j else 0.0 for j in range(k)]
         for i in range(k)]
    for i in range(k):
        piv = max(range(i, k), key=lambda r: abs(A[r][i]))
        if abs(A[piv][i]) < 1e-10:
            return {"error": "singular_matrix", "n": n, "k": k,
                    "detail": "design columns are collinear or rank-deficient"}
        A[i], A[piv] = A[piv], A[i]
        div = A[i][i]
        A[i] = [v / div for v in A[i]]
        for r in range(k):
            if r != i and abs(A[r][i]) > 1e-15:
                factor = A[r][i]
                A[r] = [a - factor * b for a, b in zip(A[r], A[i])]
    inv_scaled = [[A[i][k + j] for j in range(k)] for i in range(k)]
    scaled_xy = [xy[i] / d[i] for i in range(k)]
    beta = [sum(inv_scaled[i][j] * scaled_xy[j] for j in range(k)) / d[i] for i in range(k)]
    ys = [yy for _, yy in pairs]
    ybar = mean(ys)
    resid = [yy - sum(b * v for b, v in zip(beta, row)) for row, yy in pairs]
    sse = sum(r * r for r in resid)
    sst = sum((yy - ybar) ** 2 for yy in ys)
    r2 = 1.0 - sse / sst if sst > 0 else None
    adj_r2 = 1.0 - (1.0 - r2) * (n - 1) / (n - k - 1) if (r2 is not None and n - k - 1 > 0) else None
    mse = sse / (n - k) if n > k else None
    coef_stats = []
    for j in range(k):
        inv_diag = inv_scaled[j][j] / (d[j] * d[j])
        se = math.sqrt(max(0.0, mse * inv_diag)) if mse is not None else None
        t = beta[j] / se if se and se > 0 else None
        coef_stats.append({"coefficient": beta[j], "std_error": se, "t": t,
                           "p_value": t_p_two(t, n - k) if t is not None else None})
    F = ((sst - sse) / (k - 1)) / mse if (mse and mse > 0 and k > 1) else None
    return {"n": n, "k": k, "coefficients": coef_stats, "r_squared": r2,
            "adjusted_r_squared": adj_r2, "residual_sd": math.sqrt(mse) if mse is not None else None,
            "f_statistic": F, "f_p_value": f_p_right(F, k - 1, n - k) if F is not None else None,
            "backend": "stdlib"}


def list_input_files(input_dir):
    root = Path(input_dir)
    if not root.exists():
        return []
    return sorted(p for p in root.rglob("*") if p.is_file() and "__MACOSX" not in p.parts)


def read_sqlite(path, query=None, table=None):
    """Read-only SQLite access. Returns (headers, rows, meta)."""
    p = Path(path).resolve()
    uri = p.as_uri() + "?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    try:
        cur = con.cursor()
        cur.execute("SELECT name, type FROM sqlite_master WHERE type IN ('table','view') ORDER BY name")
        objects = cur.fetchall()
        schema = {}
        for name, kind in objects:
            cur.execute('PRAGMA table_info("%s")' % name.replace('"', '""'))
            schema[name] = {"type": kind, "columns": [{"name": r[1], "declared_type": r[2]} for r in cur.fetchall()]}
        if query:
            cur.execute(query)
            table_used = None
        else:
            table_used = table or (next((n for n, _ in objects), None))
            if not table_used:
                raise ValueError("SQLite 中无表或视图")
            cur.execute('SELECT * FROM "%s" LIMIT 200000' % table_used.replace('"', '""'))
        headers = [d[0] for d in (cur.description or [])]
        rows = [["" if v is None else str(v) for v in r] for r in cur.fetchall()]
        return headers, rows, {"kind": "sqlite", "query": query, "table": table_used,
                               "objects": schema, "rowcount": len(rows)}
    finally:
        con.close()
