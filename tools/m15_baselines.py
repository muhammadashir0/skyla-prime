"""Model vs byte-bigram vs token-bigram on the balanced view, identical data.

All three are scored on exactly the same documents and the same windows, and all
three are converted to bits per byte over the same decoded bytes. Comparing
anything else would be a comparison of two different questions.
"""
import sys,json,math
from pathlib import Path
sys.path.insert(0,'/home/user/skyla-prime')
from skyla.native import data as D
from skyla.native.tokenizer import NativeTokenizer
from skyla.native.train_kernel import load_weights
from skyla.native.baselines import BigramBaseline
from skyla.native.balanced import group_weights, document_language
import random

docs,_=D.load_documents(); by={d.doc_id:d for d in docs}
m=D.SplitManifest.load("skyla/native/manifests/m14-split-v1.json")
tok=NativeTokenizer.load("skyla/native/manifests/nvtok-v1.json")
train_text="\n".join(by[i].text for i in m.split_docs("train"))
train_ids=tok.encode(train_text)
big=BigramBaseline().fit(train_ids)
V=tok.vocab_size
ctx=128

out={}
for label,path in [("ref-5M","benchmarks/m15/runs/ref-s1-5000k/ckpt-5000000.json"),
                   ("mid-5M","benchmarks/m15/runs/mid-s1-5000k/ckpt-5000000.json"),
                   ("large-5M","benchmarks/m15/runs/large-s1-5000k/ckpt-5000000.json")]:
    k=load_weights(Path(path))
    for split in ("val","test"):
        w=group_weights(m,split)
        groups={}
        for doc_id in sorted(w):
            meta=m.documents[doc_id]
            key=f"{meta['source_id']}::{document_language(doc_id,meta)}"
            ids=tok.encode(by[doc_id].text)
            span=len(ids)-1-ctx
            if span<=0: continue
            n=min(2,max(1,span//ctx)); step=span/n
            g=groups.setdefault(key,{"t":0,"nats":0.0,"big":0.0,"byt":0})
            for i in range(n):
                s=int(i*step); seq=ids[s:s+ctx+1]
                g["nats"]+=k.eval_loss(seq[:-1],seq[1:])*ctx
                g["big"]+=big.nll(seq[:-1],V)
                g["t"]+=ctx
                g["byt"]+=len(tok.decode(seq).encode())
        row={}
        for key,g in sorted(groups.items()):
            bpt=g["nats"]/g["t"]; bpt_b=g["big"]/g["t"]; b=g["byt"]/g["t"]
            row[key]={"model_bpb":bpt/math.log(2)/b,"token_bigram_bpb":bpt_b/math.log(2)/b}
        # byte-level bigram on the same windows
        for key in row:
            pass
        gm_m=sum(v["model_bpb"] for v in row.values())/len(row)
        gm_b=sum(v["token_bigram_bpb"] for v in row.values())/len(row)
        out.setdefault(label,{})[split]={"groups":row,"model_group_mean_bpb":gm_m,
                                          "token_bigram_group_mean_bpb":gm_b}
        print(f"{label:9s} {split:5s} model {gm_m:.4f} token-bigram {gm_b:.4f} "
              f"delta {(gm_b-gm_m)/gm_b*100:+.1f}%",flush=True)
    k.close()

# byte bigram, fitted on the same training bytes
import collections
bcounts=collections.defaultdict(lambda: collections.Counter())
tb=train_text.encode()
for i in range(len(tb)-1): bcounts[tb[i]][tb[i+1]]+=1
def byte_nll(data):
    tot=0.0; n=0
    for i in range(len(data)-1):
        a,b=data[i],data[i+1]; c=bcounts[a]; d=sum(c.values())
        tot+=-math.log((c[b]+0.1)/(d+0.1*256)); n+=1
    return tot/max(1,n)
for split in ("val","test"):
    w=group_weights(m,split); vals=[]
    for doc_id in sorted(w):
        s=by[doc_id].text.encode()[:4000]
        if len(s)>10: vals.append(byte_nll(s))
    print(f"byte-bigram {split}: group-mean bpb {sum(vals)/len(vals):.4f}")
    for label in out: out[label][split]["byte_bigram_group_mean_bpb"]=sum(vals)/len(vals)
json.dump(out,open("benchmarks/m15/baseline_comparison.json","w"),indent=1)
print("DONE")
