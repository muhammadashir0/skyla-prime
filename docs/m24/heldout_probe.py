import sys, math, random, statistics
sys.path.insert(0,"/home/user/skyla-prime")
from skyla.native.kernel import NativeKernel
from skyla.native.train_kernel import init_kernel_weights
KEYS=[100,101,102,103]; MORE=[104,105,106,107]
def make(keys,n,seed,nvals=4):
    rng=random.Random(seed); VALS=list(range(200,200+nvals)); out=[]
    for _ in range(n):
        ks=rng.sample(keys,2); vs=[rng.choice(VALS) for _ in ks]
        pr=list(zip(ks,vs)); rng.shuffle(pr)
        seq=[t for p in pr for t in p]+[259]; qi=rng.randrange(2)
        out.append((seq+[pr[qi][0]],pr[qi][1]))
    return out
def train(k,data,steps,lr,seed):
    rng=random.Random(seed); mom=[0.0]*k.n_params; T=len(data[0][0])
    w=[0.0]*(T-1)+[float(T)]
    for _ in range(steps):
        k.zero_grad()
        for _ in range(32):
            seq,tgt=data[rng.randrange(len(data))]
            tg=seq[1:]+[tgt]
            k.forward(seq,targets=tg,want_logits=False,loss_weights=w)
            k.backward(seq,tg,scale=1/32,loss_weights=w)
        gn=math.sqrt(sum(g*g for g in k.grad)); gs=min(1.0,1.0/gn) if gn>0 else 1.0
        for i in range(k.n_params):
            mom[i]=0.9*mom[i]+k.grad[i]*gs; k.params[i]-=lr*mom[i]
def acc(k,data):
    ok=0
    for seq,tgt in data:
        lg=k.forward(seq,targets=None,want_logits=True)[-1]
        ok+=max(range(len(lg)),key=lambda j:lg[j])==tgt
    return ok/len(data)
tr=make(KEYS,800,10); seen=make(KEYS,300,777); ho=make(MORE,300,777)
print(f"{'cfg':<12}{'seed':>5}{'seen':>8}{'heldout':>9}")
for (d,L,steps) in ((32,1,700),(64,2,3000)):
    for seed in (1,2,3):
        k=NativeKernel(512,d,L,6); init_kernel_weights(k,seed=seed)
        train(k,tr,steps,0.05,seed)
        print(f"d{d}L{L}/{steps:<6}{seed:>5}{acc(k,seen):>8.3f}{acc(k,ho):>9.3f}",flush=True)
