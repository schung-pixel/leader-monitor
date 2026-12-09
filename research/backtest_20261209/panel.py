"""백테스트 패널: 신호일별 종목 지표와 향후 수익률."""
import numpy as np, pandas as pd, warnings
warnings.filterwarnings('ignore')
D = pd.read_pickle('hist.pkl'); meta = D['meta'].set_index('code'); bars = D['bars']

def wide(col):
    s = {}
    for k, df in bars.items():
        if df is None or not len(df): continue
        x = df.set_index('date')[col].replace(0, np.nan)
        s[k] = x
    return pd.DataFrame(s).sort_index()

C, Hh, V = wide('c'), wide('h'), wide('v')
IXK, IXQ = C.pop('KOSPI'), C.pop('KOSDAQ'); Hh = Hh.drop(columns=['KOSPI', 'KOSDAQ']); V = V.drop(columns=['KOSPI', 'KOSDAQ'])
codes = [c for c in C.columns if c in meta.index]
C, Hh, V = C[codes], Hh[codes], V[codes]
mk = meta.loc[codes, 'mkt']
IX = pd.DataFrame({c: (IXK if mk[c] == 'KOSPI' else IXQ) for c in codes})
dates = C.index
nbars = C.notna().cumsum()
Cb = C.bfill()                                   # 상장 전은 첫 가격으로(현행 코드의 min(n, len-1)과 동일)

def ret(n): return C / Cb.shift(n) - 1

r1m, r3m, r6m, r9m, r12m = ret(21), ret(63), ret(126), ret(189), ret(250)
rs_raw = 0.4 * r3m + 0.2 * r6m + 0.2 * r9m + 0.2 * r12m
hmax = Hh.rolling(250, min_periods=70).max()
pct_hi = C / hmax
newhi10 = Hh.rolling(10, min_periods=1).max() >= hmax * 0.999
rsl = C / IX
rslmax = rsl.rolling(250, min_periods=70).max()
rsl_hi = rsl / rslmax
rsl_newhi5 = rsl.rolling(5, min_periods=1).max() >= rslmax * 0.999
ma50 = C.rolling(50, min_periods=50).mean()
above50 = C > ma50
amt = C * V / 1e8
val20 = amt.rolling(20, min_periods=15).mean()
val_ratio = val20 / amt.rolling(120, min_periods=60).mean()
mcap = C.div(C.iloc[-1]) * meta.loc[codes, 'mcap']          # 현재 시총을 가격비로 환산(주식수 변화 무시)
fwd = {n: (C.shift(-n) / C - 1) - (IX.shift(-n) / IX - 1) for n in (20, 60)}   # 지수 대비 초과수익
fwd_abs = {n: C.shift(-n) / C - 1 for n in (20, 60)}
regime = pd.Series(IXK > IXK.rolling(50).mean(), index=dates)

sig_dates = [d for i, d in enumerate(dates) if d >= '20230901' and i % 5 == 0 and i + 60 < len(dates)]
rows = []
for d in sig_dates:
    i = dates.get_loc(d)
    elig = (nbars.loc[d] >= 70) & (mcap.loc[d] >= 1000) & C.loc[d].notna()
    cs = elig[elig].index
    rs = rs_raw.loc[d, cs].rank(pct=True) * 99
    # 지수 저점 이후 성과(최근 60일 지수 최저일 기준), 종목 시장 지수별
    since = {}
    for ixs, name in ((IXK, 'KOSPI'), (IXQ, 'KOSDAQ')):
        w = ixs.iloc[max(0, i - 59): i + 1]; tdt = w.idxmin()
        since[name] = (tdt, ixs.loc[d] / ixs.loc[tdt] - 1)
    st_since = pd.Series({c: C.loc[d, c] / C.loc[since[mk[c]][0], c] - 1 if pd.notna(C.loc[since[mk[c]][0], c]) else np.nan for c in cs})
    ix_since = pd.Series({c: since[mk[c]][1] for c in cs})
    df = pd.DataFrame({
        'date': d, 'code': cs, 'mkt': mk[cs].values, 'ind': meta.loc[cs, 'ind'].values, 'mcap': mcap.loc[d, cs].values,
        'RS': rs.values, 'r1m': r1m.loc[d, cs].values, 'r3m': r3m.loc[d, cs].values, 'pct_hi': pct_hi.loc[d, cs].values,
        'newhi10': newhi10.loc[d, cs].values, 'rsl_hi': rsl_hi.loc[d, cs].values, 'rsl_newhi5': rsl_newhi5.loc[d, cs].values,
        'above50': above50.loc[d, cs].values, 'gap50': (C.loc[d, cs] / ma50.loc[d, cs] - 1).values,
        'val20': val20.loc[d, cs].values, 'val_ratio': val_ratio.loc[d, cs].values,
        'st_since': st_since.values, 'ix_since': ix_since.values,
        'x20': fwd[20].loc[d, cs].values, 'x60': fwd[60].loc[d, cs].values,
        'a20': fwd_abs[20].loc[d, cs].values, 'a60': fwd_abs[60].loc[d, cs].values,
        'bull': bool(regime.loc[d]),
    })
    rows.append(df)
P = pd.concat(rows, ignore_index=True)
P['tier'] = pd.cut(P.mcap, [0, 3000, 10000, 1e12], labels=['소형', '중형', '대형'])
P.to_pickle('panel.pkl')
print(len(sig_dates), '신호일', P.date.min(), '~', P.date.max(), '행', len(P), '강세 국면 비율', round(P.drop_duplicates('date').bull.mean(), 2))
