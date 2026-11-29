import pandas as pd, numpy as np, json
from scipy import stats

ROOT='<PROJECT_ROOT>'
NEW=f'{ROOT}/fuwuqi-date/A_server_new_2026-11-08/analysis/block_summary.csv'
LEG=f'{ROOT}/archive/TOKENBIT_2026-11-07_legacy-main_A-C-D-B_v1/analysis'

LANGS=['eng_Latn','zho_Hans','jpn_Jpan','kor_Hang','spa_Latn','fra_Latn','deu_Latn','rus_Cyrl']
SHORT={'eng_Latn':'en','zho_Hans':'zh','jpn_Jpan':'ja','kor_Hang':'ko','spa_Latn':'es','fra_Latn':'fr','deu_Latn':'de','rus_Cyrl':'ru'}
ORDER=['zho_Hans','eng_Latn','rus_Cyrl','jpn_Jpan','deu_Latn','kor_Hang','spa_Latn','fra_Latn']

def prep(d):
    d=d.copy()
    d['token_s']=d['server_decode_tok_s']
    d['bit_s']=d['token_s']*8*d['bpt_med']
    d['input_tax']=d['prompt_tokens_med']/d.loc[d.lang=='eng_Latn','prompt_tokens_med'].median()
    return d

def eta2_oneway(d,val):
    g=d.groupby('lang')[val]
    grand=d[val].mean()
    ssb=sum(len(x)*(x.mean()-grand)**2 for _,x in g)
    sst=((d[val]-grand)**2).sum()
    return ssb/sst, len(d), g.ngroups

def lang_table(d):
    cols=['n_valid','prompt_tokens_med','completion_tokens_med','visible_bytes_med','bpt_med',
          'token_s','bit_s','ttft_p50_ms','server_s_per_request','server_s_per_1k_out',
          'server_s_per_MB','gpu_util_mean','gpu_power_mean_w','gpu_kj_per_MB']
    t=d.groupby('lang')[cols].median().reindex(ORDER)
    return t

def report_cell(name,d):
    t=lang_table(d)
    print(f'\n### {name}  (blocks={len(d)}, langs={d.lang.nunique()}, n_valid={int(d.n_valid.sum())})')
    show=t.copy()
    for c in ['prompt_tokens_med','completion_tokens_med','visible_bytes_med','bpt_med','token_s','bit_s','ttft_p50_ms','server_s_per_request','server_s_per_1k_out','server_s_per_MB','gpu_util_mean','gpu_power_mean_w','gpu_kj_per_MB']:
        show[c]=show[c].round(2)
    show.index=[SHORT[i] for i in show.index]
    print(show.to_string())
    # ranges
    for c in ['token_s','bit_s','bpt_med','server_s_per_MB','server_s_per_1k_out']:
        lo=t[c].min(); hi=t[c].max()
        print(f'  {c}: min={lo:.2f} max={hi:.2f} range={(hi/lo-1)*100:.1f}%')
    # eta2
    for c in ['token_s','bit_s','bpt_med','server_s_per_MB']:
        print(f'  eta2 lang {c} = {eta2_oneway(d,c)[0]*100:.2f}%')
    # rank tables
    print('  ranking (desc):')
    for label,col,asc in [('Token/s','token_s',False),('Bit/s','bit_s',False),('BPT','bpt_med',False),('s/MB','server_s_per_MB',True),('s/1k out','server_s_per_1k_out',True),('kJ/MB','gpu_kj_per_MB',True)]:
        r=t[col].sort_values(ascending=asc).index.tolist()
        print(f'    {label:9s}: '+ ' > '.join(SHORT[i] for i in r))
    # spearman across langs
    print('  spearman across langs:')
    for a,b in [('token_s','bit_s'),('bpt_med','server_s_per_MB'),('token_s','server_s_per_MB'),('bpt_med','bit_s')]:
        rho,p=stats.spearmanr(t[a],t[b]); print(f'    {a} vs {b}: rho={rho:.3f} p={p:.4g}')
    return t

print('='*100)
print('PART 1  NEW A (server primary, qwen3.8-flash-next-IQ2_XS, V100, 8 rounds x 8 langs)')
print('='*100)
new=prep(pd.read_csv(NEW))
# validation
val=json.load(open(f'{ROOT}/fuwuqi-date/A_server_new_2026-11-08/analysis/validation.json'))
print('validation:',{k:val[k] for k in ['ok','blocks','long_requests','gpu_temp_max','problems']})
print('rounds:',val['rounds'])
t_new=report_cell('NEW_A',new)

# round consistency (CV across 8 rounds per lang)
print('\nRound-to-round CV (8 rounds, %):')
for col in ['token_s','bit_s','bpt_med','server_s_per_MB']:
    cv=new.groupby('lang')[col].apply(lambda x: x.std(ddof=1)/x.mean()*100).reindex(ORDER)
    print(f'  {col:18s}: '+', '.join(f'{SHORT[i]}={cv[i]:.1f}' for i in ORDER))

# per-round median token/bit
print('\nPer-round language medians (Token/s | Bit/s):')
for r,g in new.groupby('round'):
    tt=g.set_index('lang').reindex(ORDER)
    print(f'  r{r}: '+ ' '.join(f'{SHORT[l]}:{tt.loc[l,"token_s"]:.0f}|{tt.loc[l,"bit_s"]:.0f}' for l in ORDER))

print('\n' + '='*100)
print('PART 2  LEGACY A/C/D/B (same server/model, 2026-11-07/08)')
print('='*100)

cells={}
c=prep(pd.read_csv(f'{LEG}/C/block_summary.csv')); cells['C_short_c1_cap512']=c
d=prep(pd.read_csv(f'{LEG}/D/block_summary.csv')); cells['D_long_c1_cap128']=d
b=prep(pd.read_csv(f'{LEG}/B/block_summary.csv')); cells['B_short_c4_cap128']=b
a=prep(pd.read_csv(f'{LEG}/A/block_summary.csv'))
# clean A: exclude blocks with external long requests (server prompt delta per valid req >> prompt tokens med)
a['bg_prompt_per_req']=a['server_prompt_tokens_delta']/a['n_valid'].clip(lower=1)
a_clean=a[a['bg_prompt_per_req']<500].copy()
print(f'legacy A: total {len(a)} blocks, clean {len(a_clean)} (excluded {len(a)-len(a_clean)})')
print('excluded rounds:', sorted(a.loc[a.bg_prompt_per_req>=500,'round'].tolist()))
cells['A_short_c1_cap256_clean']=a_clean

tables={}
for name,d in cells.items():
    tables[name]=report_cell(name,d)

# cross-cell replication of language medians
print('\nCross-cell Spearman of language medians:')
names=list(tables)
for i in range(len(names)):
    for j in range(i+1,len(names)):
        row=[]
        for col in ['bpt_med','server_s_per_MB','bit_s','token_s']:
            x=tables[names[i]][col]; y=tables[names[j]][col]
            rho,p=stats.spearmanr(x,y); row.append(f'{col}:{rho:.2f}')
        print(f'  {names[i]} vs {names[j]}: '+', '.join(row))

# D input tax / BPT vs English
print('\nD long-context input tax and payload premium vs English (language medians):')
td=tables['D_long_c1_cap128']
eng_p=td.loc['eng_Latn','prompt_tokens_med']; eng_b=td.loc['eng_Latn','bpt_med']
print(f'  {"lang":4s} {"prompt_tok":>10s} {"input_tax":>9s} {"BPT":>6s} {"BPT/eng":>8s} {"s/req":>7s} {"s/MB":>8s} {"s/MB/eng":>9s}')
for l in ORDER:
    r=td.loc[l]
    print(f'  {SHORT[l]:4s} {r.prompt_tokens_med:10.0f} {r.prompt_tokens_med/eng_p:9.2f} {r.bpt_med:6.2f} {r.bpt_med/eng_b:8.2f} {r.server_s_per_request:7.2f} {r.server_s_per_MB:8.0f} {r.server_s_per_MB/td.loc["eng_Latn","server_s_per_MB"]:9.2f}')

# C vs A replication (short c1)
print('\nA clean vs C: per-language BPT and s/MB ratio')
ta=tables['A_short_c1_cap256_clean']; tc=tables['C_short_c1_cap512']
for l in ORDER:
    print(f'  {SHORT[l]:4s} BPT {ta.loc[l,"bpt_med"]:.2f}/{tc.loc[l,"bpt_med"]:.2f} = {ta.loc[l,"bpt_med"]/tc.loc[l,"bpt_med"]:.3f}   s/MB {ta.loc[l,"server_s_per_MB"]:.0f}/{tc.loc[l,"server_s_per_MB"]:.0f} = {ta.loc[l,"server_s_per_MB"]/tc.loc[l,"server_s_per_MB"]:.3f}')

print('\n' + '='*100)
print('PART 3  SERVER MONITOR')
print('='*100)
mon=pd.read_csv(f'{ROOT}/fuwuqi-date/A_server_new_2026-11-08/analysis/monitor_language_summary.csv')
print('NEW A monitor per language:')
print(mon.to_string(index=False))
print('\nNEW A monitor coverage:')
mjs=json.load(open(f'{ROOT}/fuwuqi-date/A_server_new_2026-11-08/analysis/monitor_join_summary.json'))
print({k:mjs[k] for k in ['blocks','monitor_hw_rows','probe_rows','monitor_samples_per_block','probe_per_block','kv_metrics_age_max_s','throttle_s_total','crosscheck_spearman','cap_util_mean','mon_util_mean','cap_power_mean','mon_power_mean']})

lmon=pd.read_csv(f'{LEG}/monitor_block_summary.csv')
print('\nLEGACY monitor by cell:')
agg=lmon.groupby('cell').agg(blocks=('tag','size'),throttle_s=('throttle_s','sum'),
    util=('v100_util_mean','mean'),power=('v100_power_mean','mean'),
    temp_max=('v100_temp_max','max'),sm_min=('v100_sm_min','min'),
    queue_p95=('probe_queue_p95','median'),probe_itl=('probe_itl_p50','median'),
    kv_err=('kv_error_pct','mean'))
print(agg.round(2).to_string())

print('\n' + '='*100)
print('PART 4  DATA QUALITY / CROSS-CHECKS')
print('='*100)
for name,d in [('NEW_A',new)]+list(cells.items()):
    print(f'{name}: blocks={len(d)}, n_valid={int(d.n_valid.sum())}, n_transport_late={int(d.n_transport_late.sum())}, '
          f'median n/block={d.n_valid.median():.0f}, out_tok_med={d.completion_tokens_med.median():.0f}, '
          f'languages={d.lang.nunique()}')
# new A request totals
import glob
n=0; ok=0; empty=0
for p in glob.glob(f'{ROOT}/fuwuqi-date/A_server_new_2026-11-08/client_run/blocks/*/records.jsonl'):
    for line in open(p):
        r=json.loads(line); n+=1
        if r.get('status')=='ok': ok+=1
        if r.get('status')=='ok' and (r.get('payload_bytes') or 0)==0: empty+=1
print(f'NEW_A raw records: total={n}, status_ok={ok}, ok_empty={empty}')
print('\nServer /metrics new A: ok/error counts, since, engine:')
meta=json.load(open(f'{ROOT}/fuwuqi-date/A_server_new_2026-11-08/server_metrics/meta.json'))
print({k:meta[k] for k in ['counts','start_epoch','end_epoch']})
print(meta['engine']['model'], meta['engine']['version'], meta['hardware_static']['gpu_name'])
