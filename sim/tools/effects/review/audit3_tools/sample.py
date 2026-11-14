import json,random,sys,re
sys.path.insert(0,'sim/tools/effects')
import review_set as RS
d='sim/tools/effects/out/v0.111.0/'
K={'card':'cards','relic':'relics','potion':'potions','power':'powers'}
rs=json.load(open('sim/tools/effects/review/review_set.json'))
silent=sorted(f'{k}:{i}' for k,kk in K.items() for i in rs[kk])
print('silent pop',len(silent))
txt={}
for k,kk in K.items():
    for line in open(f'knowledge/source/v0.111.0/{kk}.jsonl'):
        o=json.loads(line); txt[(k,o['id'])]=o; txt[(k,o.get('model_id'))]=o
import pathlib
core=pathlib.Path('sim/Sts2Sim.Core')
try: mp=RS.multiplayer_only(core)
except Exception as e: print('mp err',e); mp=set()
print('mp',len(mp),sorted(mp))
other=[];hastxt=0
for k,kk in K.items():
    voc=json.load(open(d+kk+'.json'))['vocab']
    for i in voc[2:]:
        it=f'{k}:{i}'
        if it in silent: continue
        if (k,i) not in txt: continue
        hastxt+=1
        if k=='card' and i in mp: continue
        if k=='power' and i.endswith('_POWER') and i[:-6] in mp: continue
        other.append(it)
other=sorted(other)
print('outside with text',hastxt,'pop after mp filter',len(other))
s1=random.Random(31337).sample(silent,80); s2=random.Random(271828).sample(other,40)
json.dump({'silent':s1,'other':s2,'silent_pop':len(silent),'other_pop':len(other),'mp':sorted(mp)},open(sys.argv[1],'w'),indent=1)
print(s1);print(s2)
