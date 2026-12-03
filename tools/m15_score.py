"""Score M15 checkpoints on the balanced view and the unweighted aggregate."""
import sys,json,glob
from pathlib import Path
sys.path.insert(0,'/home/user/skyla-prime')
from skyla.native import data as D
from skyla.native.tokenizer import NativeTokenizer
from skyla.native.train_kernel import load_weights
from skyla.native.balanced import score
docs,_=D.load_documents()
m=D.SplitManifest.load("skyla/native/manifests/m14-split-v1.json")
tok=NativeTokenizer.load("skyla/native/manifests/nvtok-v1.json")
out={}
for f in sorted(glob.glob("benchmarks/m15/runs/*/ckpt-*.json")):
    k=load_weights(Path(f))
    key=f.replace("benchmarks/m15/runs/","").replace("/","|")
    row={}
    for split in ("val","test"):
        row[split]=score(k,tok,docs,m,split,ctx=k.T,windows_per_doc=2)
    out[key]={"params":k.n_params,"d_model":k.d,"n_layer":k.L,**row}
    print(f"{key:34s} val gm={row['val']['group_mean_bits_per_byte']:.4f} "
          f"unw={row['val']['unweighted_bits_per_byte']:.4f} | "
          f"test gm={row['test']['group_mean_bits_per_byte']:.4f} "
          f"unw={row['test']['unweighted_bits_per_byte']:.4f}",flush=True)
    k.close()
json.dump(out,open("benchmarks/m15/balanced_scores.json","w"),indent=1)
print("DONE")
