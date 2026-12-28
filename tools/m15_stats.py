"""Multi-seed statistics for M15, written to a machine-readable artifact."""
import sys, json, statistics as st, math, glob
from pathlib import Path
sys.path.insert(0,'/home/user/skyla-prime')

sc=json.load(open('benchmarks/m15/balanced_scores.json'))
def v(c,t,split="test",m="group_mean_bits_per_byte"):
    return sc[f"{c}-5000k|ckpt-{t}.json"][split][m]

def welch(a,b):
    na,nb=len(a),len(b); ma,mb=st.mean(a),st.mean(b)
    va,vb=(st.variance(a) if na>1 else 0.0),(st.variance(b) if nb>1 else 0.0)
    se=math.sqrt(va/na+vb/nb)
    if se==0: return None,None
    t=(ma-mb)/se
    den=(((va/na)**2/(na-1)) if na>1 else 0)+(((vb/nb)**2/(nb-1)) if nb>1 else 0)
    df=(va/na+vb/nb)**2/den if den else None
    return t,df

GROUPS={"ref":["ref-s1","ref-s2","ref-s3","ref-s4"],
        "mid":["mid-s1"],
        "large":["large-s1","large-s2","large-s3"]}
TOKENS=["614400","2500000","5000000"]

out={"schema":"skyla-m15-stats-v1",
     "metric":"test group-mean bits per byte on the balanced view",
     "note":"Larger is worse. Lower bpb is better.",
     "cells":{}}
for name,cfgs in GROUPS.items():
    out["cells"][name]={"seeds":cfgs,"params":sc[f"{cfgs[0]}-5000k|ckpt-5000000.json"]["params"],
                        "by_tokens":{}}
    for tok in TOKENS:
        xs=[v(c,tok) for c in cfgs]
        out["cells"][name]["by_tokens"][tok]={
            "n":len(xs),"mean":st.mean(xs),
            "sd":st.stdev(xs) if len(xs)>1 else None,
            "min":min(xs),"max":max(xs),"values":xs}

ref=[v(c,"5000000") for c in GROUPS["ref"]]
large=[v(c,"5000000") for c in GROUPS["large"]]
t,df=welch(ref,large)
out["H1_capacity"]={
  "comparison":"ref (224,320) vs large (941,312) at 5,000,000 tokens",
  "ref_mean":st.mean(ref),"ref_sd":st.stdev(ref),
  "large_mean":st.mean(large),"large_sd":st.stdev(large),
  "difference_bpb":st.mean(ref)-st.mean(large),
  "welch_t":t,"welch_df":df,
  "critical_t_approx":2.57,
  "ranges_overlap": not (max(large)<min(ref)),
  "verdict":"NOT SIGNIFICANT" if (t is None or abs(t)<2.57) else "SIGNIFICANT",
  "n_ref":len(ref),"n_large":len(large)}

exp={}
for name,cfgs in (("ref",GROUPS["ref"]),("large",GROUPS["large"])):
    a=[v(c,"614400") for c in cfgs]; b=[v(c,"5000000") for c in cfgs]
    d=[x-y for x,y in zip(a,b)]
    t2,df2=welch(a,b)
    exp[name]={"from_mean":st.mean(a),"to_mean":st.mean(b),
               "gain_bpb":st.mean(a)-st.mean(b),"paired_deltas":d,
               "all_seeds_improve":all(x>0 for x in d),
               "welch_t":t2,"welch_df":df2,"n":len(d)}
out["H2_exposure"]=exp

out["effect_sizes"]={
  "capacity_224k_to_941k":st.mean(ref)-st.mean(large),
  "exposure_614k_to_5M_at_ref":exp["ref"]["gain_bpb"],
  "exposure_over_capacity":exp["ref"]["gain_bpb"]/(st.mean(ref)-st.mean(large)),
  "capacity_in_seed_sds":(st.mean(ref)-st.mean(large))/st.stdev(ref)}
Path("benchmarks/m15/stats.json").write_text(json.dumps(out,indent=1)+"\n")
print(json.dumps({k:out[k] for k in ("H1_capacity","effect_sizes")},indent=1))
print("H2:",json.dumps({k:{kk:vv for kk,vv in val.items() if kk!='paired_deltas'} for k,val in exp.items()},indent=1))
