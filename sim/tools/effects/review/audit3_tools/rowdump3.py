# independent v3 row decoder: int rows + manifest enums only
import json,sys,re
WT=sys.argv[1]; d=WT+'/sim/tools/effects/out/v0.111.0/'
m=json.load(open(d+'manifest.json')); E=m['enums']; F=m['fields']
K={'card':'cards','relic':'relics','potion':'potions','power':'powers'}
T={k:json.load(open(d+k+'.json')) for k in K.values()}
TXT={}
for k in K.values():
    for line in open(WT+'/knowledge/source/v0.111.0/'+k+'.jsonl'):
        o=json.loads(line); TXT[(k,o.get('id'))]=o; TXT[(k,o.get('model_id'))]=o
ENUMF={'trigger':'trigger','freq':'freq','cond':'cond','effect':'effect','scope':'scope','family':'family','pile':'pile','amount_kind':'amount_kind','count_of':'count_of','trig_filter':'trig_filter','duration':'duration','orb':'orb','enchant':'enchant'}
def nm(e,v):
    try: return E[e][v]
    except Exception: return f'?{v}'
def bits(v,lst): return '|'.join(lst[b] if b<len(lst) else f'bit{b}' for b in range(32) if v>>b&1)
items=json.load(open(sys.argv[2]))[sys.argv[3]]
for item in items:
    kind,iid=item.split(':'); t=T[K[kind]]; i=t['vocab'].index(iid); r=dict(zip(t['fields'],t['rows'][i]))
    assert t['fields']==F
    o=TXT.get((K[kind],iid),{})
    src=o.get('source',{}); eng=o.get('localized',{}).get('eng',{})
    print('=='+item, nm('parse_status',r['parse_status']),'ncl',r['n_clauses'],'drop',r['n_dropped'],'def',r['has_def'],'txt',r['has_text'])
    print('  TITLE',eng.get('title'),'|',src.get('base_constructor'))
    print('  TPL',repr(eng.get('description_template')))
    if eng.get('smart_template'): print('  SMART',repr(eng.get('smart_template')))
    ne=[re.sub(r'global::_003C_003Ez__ReadOnly\w+<\w+>','',x).replace('protected override IEnumerable<DynamicVar> CanonicalVars => ','')[:260] for x in src.get('numeric_expressions',[])]
    if ne: print('  VARS',ne[:3])
    up=src.get('upgrade_source')
    if up: print('  UPG',re.sub(r'\s+',' ',up)[:200])
    for c in range(m['max_clauses']):
        p=f'c{c}.'
        if not any(r[p+f] for f in m['clause_fields']+m['clause_fields_v2']+m['clause_fields_v3']): continue
        s=[]
        for fld in m['clause_fields']+m['clause_fields_v2']+m['clause_fields_v3']:
            v=r[p+fld]
            if not v: continue
            if fld in ENUMF: v=nm(ENUMF[fld],v)
            elif fld=='power_id': v=T['powers']['vocab'][v]
            elif fld=='card_id': v=T['cards']['vocab'][v]
            elif fld in('filter_mask','obj_mask'): v=bits(v,E['trig_filter'])
            elif fld=='source': v=bits(v,list(m['source_bits']))
            s.append(f'{fld}={v}')
        print('  C%d'%c,' '.join(s))
    print('  ITEM',' '.join(k for k in F if '.' not in k and ':' in k and r[k] and (k.startswith('slot') or k.startswith('kw'))))
    print('  SUM',' '.join(k for k in F if ':' in k and r[k] and not (k.startswith('slot') or k.startswith('kw'))))
