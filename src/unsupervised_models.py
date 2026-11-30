"""
Unsupervised model comparison for protocol-deviation detection.

Setting (early warning): each patient is represented only by the FIRST k events of their record, so the
deviation event is never visible. Every model is fitted WITHOUT labels on the training folds (stratified
5-fold CV) and then applied to the held-out fold. The deviation flag is used only to *evaluate* a model.

Two families are compared on a common footing:
  * anomaly / density models  -> produce a deviation-risk score (higher = more unusual)
  * clustering models         -> produce a 2-way partition

Common selection metric: Adjusted Rand Index (ARI) between the model's hard partition and the deviation
flag. ARI is permutation-invariant, so no model needs its clusters re-labelled using the answers.
Score-based models additionally report ROC-AUC / average precision / F1.

One piece of prior knowledge is given to threshold-based anomaly models: the expected share of deviating
patients ("contamination"), set to the dataset's deviation rate.

Run from the project root:   python -m src.unsupervised_models
"""
from collections import Counter, defaultdict
import math
import numpy as np
import pandas as pd
from sklearn.cluster import AgglomerativeClustering, Birch, KMeans
from sklearn.decomposition import PCA, TruncatedSVD
from sklearn.ensemble import IsolationForest
from sklearn.feature_extraction.text import CountVectorizer
from sklearn.metrics import (adjusted_rand_score, average_precision_score, f1_score,
                             normalized_mutual_info_score, roc_auc_score, silhouette_score)
from sklearn.mixture import GaussianMixture
from sklearn.model_selection import StratifiedKFold
from sklearn.neighbors import KNeighborsClassifier, LocalOutlierFactor
from sklearn.neural_network import MLPRegressor
from sklearn.svm import OneClassSVM

from src.data_preprocessing import load_and_clean_data
from src.sequence_builder import build_sequences
from src.prefixspan_mining import mine_patterns

DEV = "Protocol Deviation"


def _analyzer(p):                       # events + ordered bigrams
    return list(p) + [a + ">" + b for a, b in zip(p, p[1:])]


def _subseq(seq, sub):
    it = iter(seq)
    return all(any(x == s for x in it) for s in sub)


# ============================================================ anomaly / density models
class Ctx:
    def __init__(self, Xtr, pre_tr, full_tr, contamination):
        self.X, self.pre, self.full, self.c = Xtr, pre_tr, full_tr, contamination


class IsoForest:
    name, family, thr_mode = "Isolation Forest", "Anomaly detection", "quantile"
    def fit(self, c): self.m = IsolationForest(n_estimators=200, contamination=c.c, random_state=0).fit(c.X)
    def score(self, X, pre): return -self.m.score_samples(X)


class LOF:
    name, family, thr_mode = "Local Outlier Factor", "Anomaly detection", "quantile"
    def fit(self, c):
        self.m = LocalOutlierFactor(n_neighbors=50, novelty=True).fit(self._j(c.X))
    @staticmethod
    def _j(X): return X + np.random.RandomState(0).normal(0, 1e-3, X.shape)   # break duplicate-point ties
    def score(self, X, pre): return -self.m.score_samples(self._j(X))


class OCSVM:
    name, family, thr_mode = "One-Class SVM", "Anomaly detection", "quantile"
    def fit(self, c):
        idx = np.random.RandomState(0).choice(len(c.X), min(3000, len(c.X)), replace=False)
        self.m = OneClassSVM(kernel="rbf", gamma="scale", nu=min(max(c.c, 0.01), 0.99)).fit(c.X[idx])
    def score(self, X, pre): return -self.m.decision_function(X)


class PCARecon:
    name, family, thr_mode = "PCA reconstruction error", "Anomaly detection", "quantile"
    def fit(self, c): self.m = PCA(n_components=min(5, c.X.shape[1] - 1), random_state=0).fit(c.X)
    def score(self, X, pre): return ((X - self.m.inverse_transform(self.m.transform(X))) ** 2).sum(1)


class Autoencoder:
    name, family, thr_mode = "Autoencoder (MLP)", "Anomaly detection", "quantile"
    def fit(self, c): self.m = MLPRegressor(hidden_layer_sizes=(8,), max_iter=400, random_state=0).fit(c.X, c.X)
    def score(self, X, pre): return ((X - self.m.predict(X)) ** 2).mean(1)


class GMMDensity:
    name, family, thr_mode = "Gaussian mixture density", "Anomaly detection", "quantile"
    def fit(self, c):
        self.s = TruncatedSVD(8, random_state=0).fit(c.X)
        self.m = GaussianMixture(4, reg_covar=1e-3, random_state=0).fit(self.s.transform(c.X))
    def score(self, X, pre): return -self.m.score_samples(self.s.transform(X))


class MarkovLik:
    """First-order Markov chain over events; sequences with low likelihood are 'unusual'."""
    name, family, thr_mode = "Markov chain likelihood", "Sequence model", "quantile"
    def fit(self, c):
        self.T, self.V = defaultdict(Counter), {e for p in c.pre for e in p} | {"<s>"}
        for p in c.pre:
            s = ["<s>"] + list(p)
            for a, b in zip(s, s[1:]): self.T[a][b] += 1
    def score(self, X, pre):
        out = []
        for p in pre:
            s, ll = ["<s>"] + list(p), 0.0
            for a, b in zip(s, s[1:]):
                row = self.T[a]
                ll += math.log((row[b] + 1) / (sum(row.values()) + len(self.V)))
            out.append(-ll)
        return np.array(out)


class PrefixSpanRules:
    """The project's original model: sequential patterns ending in a deviation event become rules."""
    # Unlike every other model, this one is trained on FULL sequences, which contain the deviation event
    # (it is the mining target). That is extra information, so results report it separately ("uses_deviation_event").
    name, family, thr_mode = "PrefixSpan rule miner", "Pattern mining", "fixed"
    uses_deviation_event = True
    thr = 0.5
    def __init__(self, min_support=100): self.ms = min_support
    def fit(self, c):
        pats = [(s, p) for s, p in mine_patterns(list(c.full), self.ms) if len(p) > 1 and p[-1] == DEV]
        self.rules = [(p[:-1], s / max(1, sum(1 for q in c.full if _subseq(q, p[:-1])))) for s, p in pats]
    def score(self, X, pre):
        return np.array([max([cf for r, cf in self.rules if _subseq(p, r)], default=0.0) for p in pre])


ANOMALY = [IsoForest, LOF, OCSVM, PCARecon, Autoencoder, GMMDensity, MarkovLik, PrefixSpanRules]


# ============================================================ clustering models
class _Cluster:
    family = "Clustering"
    def fit_predict(self, X): raise NotImplementedError
    def predict(self, X): return self.knn.predict(X)
    def fit(self, X):
        self.lab = self.fit_predict(X)
        self.knn = KNeighborsClassifier(1).fit(X, self.lab)      # inductive extension to unseen patients
        return self


class KMeansC(_Cluster):
    name = "K-Means (k=2)"
    def fit_predict(self, X): self.m = KMeans(2, n_init=10, random_state=0).fit(X); return self.m.labels_
    def predict(self, X): return self.m.predict(X)


class WardC(_Cluster):
    name = "Agglomerative, Ward (k=2)"
    def fit_predict(self, X): return AgglomerativeClustering(2, linkage="ward").fit_predict(X)


class GMMC(_Cluster):
    name = "Gaussian mixture clustering (k=2)"
    def fit_predict(self, X):
        self.s = TruncatedSVD(8, random_state=0).fit(X)
        self.m = GaussianMixture(2, reg_covar=1e-3, random_state=0).fit(self.s.transform(X))
        return self.m.predict(self.s.transform(X))
    def predict(self, X): return self.m.predict(self.s.transform(X))


class BirchC(_Cluster):
    name = "BIRCH (k=2)"
    def fit_predict(self, X): self.m = Birch(n_clusters=2).fit(X); return self.m.labels_
    def predict(self, X): return self.m.predict(X)


CLUSTER = [KMeansC, WardC, GMMC, BirchC]


# ============================================================ evaluation
def _sil(X, lab):
    if len(set(lab)) < 2: return np.nan
    return silhouette_score(X, lab, sample_size=min(3000, len(X)), random_state=0)


def run(csv="data/dataset.csv", ks=(2, 3), folds=5, seed=42, progress=None):
    """progress(done, total, label) is called after each fit (used by the web UI)."""
    df = load_and_clean_data(csv)
    seqs = build_sequences(df)
    y = df.groupby("patient_id")["deviation_flag"].max().to_numpy()
    contamination = float(y.mean())
    n_models = len(ANOMALY) + len(CLUSTER)
    total, done, rows = len(ks) * n_models * folds, 0, []

    for k in ks:
        pre = [tuple(s[:k]) for s in seqs]
        assert all(DEV not in p for p in pre)
        splits = list(StratifiedKFold(folds, shuffle=True, random_state=seed).split(pre, y))
        per = {M: [] for M in ANOMALY + CLUSTER}
        for tr, te in splits:
            vec = CountVectorizer(analyzer=_analyzer)
            Xtr = vec.fit_transform([pre[i] for i in tr]).toarray().astype(float)
            Xte = vec.transform([pre[i] for i in te]).toarray().astype(float)
            pre_tr, pre_te = [pre[i] for i in tr], [pre[i] for i in te]
            ctx = Ctx(Xtr, pre_tr, [seqs[i] for i in tr], contamination)       # NOTE: no labels in ctx
            yte = y[te]

            for M in ANOMALY:
                m = M(); m.fit(ctx)
                sc = m.score(Xte, pre_te)
                thr = m.thr if m.thr_mode == "fixed" else np.quantile(m.score(Xtr, pre_tr), 1 - contamination)
                yhat = (sc >= thr).astype(int) if m.thr_mode == "fixed" else (sc > thr).astype(int)
                per[M].append(dict(
                    ari=adjusted_rand_score(yte, yhat), nmi=normalized_mutual_info_score(yte, yhat),
                    auc=roc_auc_score(yte, sc) if len(set(sc)) > 1 else 0.5,
                    ap=average_precision_score(yte, sc), f1=f1_score(yte, yhat, zero_division=0),
                    silhouette=np.nan))
                done += 1
                if progress: progress(done, total, f"{M.name}, first {k} events")

            for M in CLUSTER:
                m = M().fit(Xtr)
                lab = m.predict(Xte)
                per[M].append(dict(ari=adjusted_rand_score(yte, lab), nmi=normalized_mutual_info_score(yte, lab),
                                   auc=np.nan, ap=np.nan, f1=np.nan, silhouette=_sil(Xte, lab)))
                done += 1
                if progress: progress(done, total, f"{M.name}, first {k} events")

        for M, lst in per.items():
            d = pd.DataFrame(lst)
            rows.append({"k_events": k, "model": M.name, "family": M.family,
                         **{f"{c}_mean": d[c].mean() for c in d}, **{f"{c}_std": d[c].std() for c in d}})
            if progress is None:
                print(f"k={k} {M.name:36s} ARI={d.ari.mean():.3f} NMI={d.nmi.mean():.3f} AUC={d.auc.mean():.3f}", flush=True)
    return pd.DataFrame(rows)


def select_best(res):
    """Best = highest ARI averaged over the k values; models within one SD of the best are listed as ties.
    Also reports the best model that never sees the deviation event in its training data."""
    g = res.groupby(["model", "family"]).agg(ari=("ari_mean", "mean"), sd=("ari_std", "mean")).reset_index()
    g["uses_deviation_event"] = g.model.eq(PrefixSpanRules.name)
    g = g.sort_values("ari", ascending=False).reset_index(drop=True)

    def pick(frame):
        b = frame.iloc[0]
        tied = frame[(frame.ari >= b.ari - b.sd) & (frame.model != b.model)].model.tolist()
        return {"model": b.model, "family": b.family, "ari": float(b.ari), "sd": float(b.sd), "tied_within_1sd": tied}

    return {"overall": pick(g), "label_free": pick(g[~g.uses_deviation_event]),
            "ranking": [{"model": r.model, "family": r.family, "ari": float(r.ari),
                         "uses_deviation_event": bool(r.uses_deviation_event)} for r in g.itertuples()]}


if __name__ == "__main__":
    res = run()
    res.to_csv("results/unsupervised_comparison.csv", index=False)
    print(select_best(res))
