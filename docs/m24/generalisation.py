"""Corrected generalisation study: separate key-generalisation from value-generalisation."""
import sys, math, random, statistics
sys.path.insert(0,"/home/user/skyla-prime")
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import init_kernel_weights
SEP=259
KA,KB=[100,101,102,103],[104,105,106,107]
VA,VB=[200,201,202,203],[204,205,206,207]
def make(keys,vals,n,seed):
    rng=random.Random(seed); out=[]
    for _ in range(n):
        ks=rng.sample(keys,2); vs=[rng.choice(vals) for _ in ks]
        pr=list(zip(ks,vs)); rng.shuffle(pr)
        seq=[t for p in pr for t in p]+[SEP]; qi=rng.randrange(2)
        out.append((seq+[pr[qi][0]],pr[qi][1]))
    return out
def train(k,data,steps,lr,seed,batch=32):
    rng=random.Random(seed); mom=[0.0]*k.n_params; T=len(data[0][0])
    w=[0.0]*(T-1)+[float(T)]
    for _ in range(steps):
        k.zero_grad()
        for _ in range(batch):
            seq,tgt=data[rng.randrange(len(data))]
            tg=seq[1:]+[tgt]
            k.forward(seq,targets=tg,want_logits=False,loss_weights=w)
            k.backward(seq,tg,scale=1/batch,loss_weights=w)
        gn=math.sqrt(sum(g*g for g in k.grad)); gs=min(1.0,1.0/gn) if gn>0 else 1.0
        for i in range(k.n_params):
            mom[i]=0.9*mom[i]+k.grad[i]*gs; k.params[i]-=lr*mom[i]
def soft(x):
    m=max(x); e=[math.exp(v-m) for v in x]; s=sum(e); return [v/s for v in e]
def evaluate(k,data):
    ok=0; kls=[]
    for seq,tgt in data:
        lg=k.forward(seq,targets=None,want_logits=True)[-1]
        ok+= max(range(len(lg)),key=lambda j:lg[j])==tgt
        p=soft(lg)
        alt=seq[:-1]+[seq[0] if seq[2]!=seq[0] else seq[1]]
        q=soft(k.forward(alt,targets=None,want_logits=True)[-1])
        kls.append(sum(a*math.log2(a/b) for a,b in zip(p,q) if a>0 and b>0))
    return ok/len(data), statistics.mean(kls)
TR=make(KA,VA,800,10)
COND={"seen":make(KA,VA,300,777),
      "heldout keys":make(KB,VA,300,777),
      "heldout values":make(KA,VB,300,777),
      "both heldout":make(KB,VB,300,777)}
print(f"{'seed':>5} " + " ".join(f"{c:>16}" for c in COND), flush=True)
rows={c:[] for c in COND}
for seed in (1,2,3):
    k=NativeKernel(512,64,2,6); init_kernel_weights(k,seed=seed)
    train(k,TR,2500,0.05,seed)
    cells=[]
    for c,d in COND.items():
        a,q=evaluate(k,d); rows[c].append((a,q)); cells.append(f"{a:.3f}/{q:.3f}")
    print(f"{seed:>5} " + " ".join(f"{x:>16}" for x in cells), flush=True)
print("\nmean acc / mean qKL bits  (chance = 1/4 = 0.250)")
for c,v in rows.items():
    print(f"  {c:<16} acc {statistics.mean(a for a,_ in v):.3f}  qKL {statistics.mean(q for _,q in v):.3f}")
