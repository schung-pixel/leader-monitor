import numpy as np, pandas as pd, itertools, warnings
warnings.filterwarnings('ignore')
P = pd.read_pickle('panel.pkl')
P = P[P.x20.notna() & P.x60.notna()]

def base(rs=80, rsl=0.95, val=30):
    return (P.RS >= rs) & (P.rsl_hi >= rsl) & (P.val20 >= val) & P.above50

price_ok = (P.pct_hi >= 0.85) | ((P.ix_since > 0.05) & (P.st_since >= 1.5 * P.ix_since))
hot = (P.r1m > 0.5) | (P.gap50 > 0.3)
V = {
    'V0 현행': base(),
    'V1 +가격조건': base() & price_ok,
    'V2 +거래대금50': base(val=50) & price_ok,
    'V3 +과열제외': base(val=50) & price_ok & ~hot,
}

def stats(mask, label, ref=None):
    s = P[mask]
    if not len(s): return None
    # 날짜별 평균을 먼저 구해 날짜 가중으로 평균(같은 날 몰린 신호의 과대 반영 방지)
    by = s.groupby('date')[['x20', 'x60']].mean()
    univ = P.groupby('date')[['x20', 'x60']].mean().loc[by.index]
    return {'구분': label, '신호(종목일)': len(s), '신호일': len(by), '일평균 종목': round(len(s) / len(by), 1),
            '20일 초과(날짜평균)': by.x20.mean(), '20일 전체대비': (by.x20 - univ.x20).mean(),
            '60일 초과(날짜평균)': by.x60.mean(), '60일 전체대비': (by.x60 - univ.x60).mean(),
            '20일 적중률': (s.x20 > 0).mean(), '60일 적중률': (s.x60 > 0).mean(),
            '20일 하위10%': s.x20.quantile(.1), '20일 중앙값': s.x20.median()}

def show(rows, title):
    df = pd.DataFrame([r for r in rows if r]).set_index('구분')
    pc = [c for c in df.columns if '초과' in c or '대비' in c or '적중' in c or '하위' in c or '중앙' in c]
    df[pc] = (df[pc] * 100).round(1)
    print(f'\n=== {title}'); print(df.to_string())
    return df

out = {}
out['all'] = show([stats(P.code.notna(), '전체 종목(기준선)')] + [stats(m, k) for k, m in V.items()], '변형별 성과(%)')

rows = []
for t in ['소형', '중형', '대형']:
    tm = P.tier == t
    rows.append(stats(tm, f'{t} 전체'))
    for k in ('V0 현행', 'V3 +과열제외'):
        rows.append(stats(V[k] & tm, f'{t} {k}'))
out['tier'] = show(rows, '시총 구간별(%)')

rows = []
for b, nm in ((True, '강세(코스피 50일선 위)'), (False, '약세(50일선 아래)')):
    bm = P.bull == b
    rows.append(stats(bm, f'{nm} 전체'))
    for k in V: rows.append(stats(V[k] & bm, f'{nm} {k}'))
out['regime'] = show(rows, '국면별(%)')

rows = []
for rs, rsl, val in itertools.product((70, 80, 90), (0.90, 0.95, 1.00), (30, 50, 100)):
    rows.append(stats(base(rs, rsl, val), f'RS{rs} RSL{int(rsl*100)} 거래{val}'))
g = show(rows, '민감도(현행 구조, %)')
out['grid'] = g

# 과열 단독 효과
rows = [stats(base() & hot, 'V0 중 과열'), stats(base() & ~hot, 'V0 중 비과열'),
        stats(base() & ~price_ok, 'V0 중 가격조건 미달(RS선 착시)'), stats(base() & price_ok, 'V0 중 가격조건 충족')]
out['split'] = show(rows, '현행 후보 쪼개 보기(%)')

# 업종 점수(가격 지표만) 상위 업종 바스켓
res = []
for d, g in P.groupby('date'):
    ig = g.groupby('ind').agg(n=('code', 'size'), nh=('newhi10', 'mean'), rl=('rsl_newhi5', 'mean'), rs=('RS', 'median'),
                              vr=('val_ratio', 'median'), x20=('x20', 'mean'), x60=('x60', 'mean'))
    ig = ig[ig.n >= 4]
    ig['score'] = ig.nh.rank(pct=True) * 25 + ig.rl.rank(pct=True) * 20 + ig.rs.rank(pct=True) * 20 + ig.vr.rank(pct=True) * 15
    ig = ig.sort_values('score', ascending=False)
    # 소수 업종 보정판: 종목 6개 이상만
    ig6 = ig[ig.n >= 6]
    res.append({'date': d, 'top3_20': ig.head(3).x20.mean(), 'top3_60': ig.head(3).x60.mean(),
                'top3n6_20': ig6.head(3).x20.mean(), 'top3n6_60': ig6.head(3).x60.mean(),
                'bot3_20': ig.tail(3).x20.mean(), 'all_20': ig.x20.mean(), 'all_60': ig.x60.mean()})
R = pd.DataFrame(res)
print('\n=== 업종 점수 바스켓(날짜 평균, %)')
for c in ['top3_20', 'top3n6_20', 'bot3_20', 'all_20', 'top3_60', 'top3n6_60', 'all_60']:
    print(f'{c:10s} {R[c].mean()*100:6.2f}  상위가 전체보다 나은 날 비율' if False else f'{c:10s} {R[c].mean()*100:6.2f}')
print('상위3이 업종 평균을 이긴 날(20일):', round((R.top3_20 > R.all_20).mean() * 100, 1), '%,  종목6개 이상 버전:', round((R.top3n6_20 > R.all_20).mean() * 100, 1), '%')
pd.to_pickle(out, 'results.pkl'); R.to_pickle('ind_basket.pkl')
