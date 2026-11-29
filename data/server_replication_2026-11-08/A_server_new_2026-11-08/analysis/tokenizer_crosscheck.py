import pandas as pd, numpy as np, glob, json, re
from scipy import stats
ROOT='<PROJECT_ROOT>'
LANGS=['eng_Latn','zho_Hans','jpn_Jpan','kor_Hang','spa_Latn','fra_Latn','deu_Latn','rus_Cyrl']
SHORT={'eng_Latn':'en','zho_Hans':'zh','jpn_Jpan':'ja','kor_Hang':'ko','spa_Latn':'es','fra_Latn':'fr','deu_Latn':'de','rus_Cyrl':'ru'}
ORDER=['zho_Hans','eng_Latn','rus_Cyrl','jpn_Jpan','deu_Latn','kor_Hang','spa_Latn','fra_Latn']

# ---------- local paper dataset ----------
loc=pd.read_csv(f'{ROOT}/token/token/benchmark/results/raw/11.15_locked_q8_v100/derived/all_runs.csv')
A=loc[loc.experiment=='A_fixed_tokens']
print('LOCAL A rows',len(A),'models',A.model.nunique(),'langs',A.language.nunique())
# valid-run means, same basis as paper table A-lang
g=A.groupby('language').agg(n=('eval_count','size'),bpt=('bytes_per_token','mean'),
    tok_per_char=('token_per_char','mean'),bytes_per_char=('bytes_per_char','mean'),
    tok_s=('token_per_second','mean'),bit_s=('bit_per_second','mean')).reindex(ORDER)
print('\nLOCAL A language means:')
print(g.round(3).to_string())
print('\nPaper Table A-lang values: zh 3.60 en 4.63 ru 5.47 ja 4.01 de 4.01 ko 3.87 es 3.91 fr 3.92')

# local model x lang BPT (paper Table bpt-cells)
bpt=A.groupby(['model','language']).bytes_per_token.mean().unstack().reindex(columns=ORDER)
print('\nLOCAL A BPT model x language:')
print(bpt.round(2).to_string())

# ---------- server raw records: new A ----------
def records(path):
    rows=[]
    for line in open(path):
        r=json.loads(line)
        if r.get('status')!='ok': continue
        rows.append(r)
    return rows

recs=[]
for p in glob.glob(f'{ROOT}/fuwuqi-date/A_server_new_2026-11-08/client_run/blocks/*/records.jsonl'):
    for r in records(p):
        recs.append(r)
sr=pd.DataFrame(recs)
sr['out_tok_per_char']=sr.n_out/sr.char_count.replace(0,np.nan)
sr['out_bytes_per_char']=sr.payload_bytes/sr.char_count.replace(0,np.nan)
sr['in_tok_per_char']=sr.prompt_tokens/sr.input_chars.replace(0,np.nan)
sr['in_tok_per_byte']=sr.prompt_tokens/sr.input_bytes.replace(0,np.nan)
print('\nNEW A raw rows',len(sr),'langs',sr.lang.nunique())
sg=sr.groupby('lang').agg(n=('n_out','size'),
    out_tok=('n_out','mean'),out_chars=('char_count','mean'),
    out_bpt=('payload_bytes',lambda x: np.nan),
    tok_per_char=('out_tok_per_char','median'),bytes_per_char=('out_bytes_per_char','median'),
    in_tok_per_char=('in_tok_per_char','median'),in_tok_per_byte=('in_tok_per_byte','median'),
    prompt_tok=('prompt_tokens','median')).reindex(ORDER)
sg['out_bpt']=sr.groupby('lang').apply(lambda d: d.payload_bytes.sum()/d.n_out.sum()).reindex(ORDER)
# input tax per byte vs eng
sg['in_tax_byte']=sg.in_tok_per_byte/sg.loc['eng_Latn','in_tok_per_byte']
sg['in_tax_char']=sg.in_tok_per_char/sg.loc['eng_Latn','in_tok_per_char']
print('\nNEW A tokenizer/composition per language (medians; BPT from sums):')
print(sg.round(4).to_string())

# ---------- server legacy records: C, D, B ----------
for cell in ['C','D','B']:
    recs=[]
    for p in glob.glob(f'{ROOT}/archive/TOKENBIT_2026-11-07_legacy-main_A-C-D-B_v1/client_runs/{cell}/blocks/*/records.jsonl'):
        for r in records(p): recs.append(r)
    d=pd.DataFrame(recs)
    d['out_tok_per_char']=d.n_out/d.char_count.replace(0,np.nan)
    d['out_bytes_per_char']=d.payload_bytes/d.char_count.replace(0,np.nan)
    d['in_tok_per_char']=d.prompt_tokens/d.input_chars.replace(0,np.nan)
    d['in_tok_per_byte']=d.prompt_tokens/d.input_bytes.replace(0,np.nan)
    gg=d.groupby('lang').agg(n=('n_out','size'),
        tok_per_char=('out_tok_per_char','median'),bytes_per_char=('out_bytes_per_char','median'),
        in_tok_per_char=('in_tok_per_char','median'),in_tok_per_byte=('in_tok_per_byte','median'),
        prompt_tok=('prompt_tokens','median')).reindex(ORDER)
    gg['bpt']=d.groupby('lang').apply(lambda x: x.payload_bytes.sum()/x.n_out.sum()).reindex(ORDER)
    gg['in_tax_byte']=gg.in_tok_per_byte/gg.loc['eng_Latn','in_tok_per_byte']
    gg['in_tax_char']=gg.in_tok_per_char/gg.loc['eng_Latn','in_tok_per_char']
    print(f'\nLEGACY {cell} tokenizer/composition per language:')
    print(gg.round(4).to_string())

# compare server vs local BPT by language
print('\nServer new A BPT vs local 5-model mean BPT:')
cmp=pd.DataFrame({'local_bpt':g.bpt,'server_bpt':sg.out_bpt})
cmp['ratio']=cmp.server_bpt/cmp.local_bpt
print(cmp.round(3).to_string())

# refine legacy A clean by timestamp window
print('\nRefine legacy A clean by timestamp:')
sm=pd.read_csv(f'{ROOT}/archive/TOKENBIT_2026-11-07_legacy-main_A-C-D-B_v1/analysis/A/block_summary.csv')
starts={}
for p in glob.glob(f'{ROOT}/archive/TOKENBIT_2026-11-07_legacy-main_A-C-D-B_v1/client_runs/A/blocks/*/meta.json'):
    m=json.load(open(p)); starts[m['tag']]=m['started_at']
sm['started_at']=sm.tag.map(starts)
def dirty(t):
    return '2026-11-07T18:33' <= t <= '2026-11-07T19:32:59'
sm['dirty']=sm.started_at.map(dirty)
print('dirty blocks',sm.dirty.sum(),'clean',(~sm.dirty).sum())
print('dirty by lang:',sm[sm.dirty].lang.value_counts().to_dict())
cl=sm[~sm.dirty]
cl['token_s']=cl.server_decode_tok_s; cl['bit_s']=cl.token_s*8*cl.bpt_med
t=cl.groupby('lang').agg(blocks=('tag','size'),n=('n_valid','sum'),bpt=('bpt_med','median'),token_s=('token_s','median'),bit_s=('bit_s','median'),sMB=('server_s_per_MB','median'),s1k=('server_s_per_1k_out','median')).reindex(ORDER)
print(t.round(2).to_string())
print('ranges token %.1f%% bit %.1f%% bpt %.1f%% sMB %.1f%%'%(
 (t.token_s.max()/t.token_s.min()-1)*100,(t.bit_s.max()/t.bit_s.min()-1)*100,
 (t.bpt.max()/t.bpt.min()-1)*100,(t.sMB.max()/t.sMB.min()-1)*100))
