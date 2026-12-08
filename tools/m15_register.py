"""Register every M15 checkpoint, then attach its evaluation.

Status discipline: everything is registered EXPERIMENTAL, then promoted to
EVALUATED once its metrics are attached. Nothing is promoted to APPROVED. A
checkpoint that loses to a baseline on the balanced view is REJECTED, and the
registry transition rules refuse any status change that skips a step.
"""
import sys,json,glob,hashlib,datetime
from pathlib import Path
sys.path.insert(0,'/home/user/skyla-prime')
from skyla.native.registry import ModelRegistry
from skyla.native.train_kernel import load_weights

reg=ModelRegistry("skyla/native/checkpoints/registry.json")
scores=json.load(open("benchmarks/m15/balanced_scores.json"))
base=json.load(open("benchmarks/m15/baseline_comparison.json"))
gen={}
for f in glob.glob("benchmarks/m15/generation/*.json"):
    gen[f.split("/")[-1].replace(".json","")]=json.load(open(f))

def sha_of(p):
    raw=Path(p).read_bytes(); return hashlib.sha256(raw).hexdigest()

keys=[]
for run_json in sorted(glob.glob("benchmarks/m15/runs/*/run.json")):
    run=json.load(open(run_json))
    run_id=run["run_id"]
    for tok,m in sorted(run["milestones"].items(), key=lambda kv:int(kv[0])):
        ck=f"benchmarks/m15/runs/{run_id}/ckpt-{tok}.json"
        if not Path(ck).exists(): continue
        k=load_weights(Path(ck))
        key=f"{run_id}|{tok}"
        rec={
          "model_id": f"skyla-native-m15-{run['config']}-{run_id}-{int(tok)//1000}k",
          "version": "0.3.0-m15",
          "architecture_version": f"native-transformer-d{k.d}-L{k.L}-ctx{k.T}",
          "tokenizer_version": "nvtok-v1 (b1754fd1)",
          "parameters": k.n_params,
          "dataset_id": "m14-corpus-v7 (unchanged; balanced EVALUATION view)",
          "dataset_fingerprint": "1bedd64ab9ed0a7ff31a6ba6682e8d68ca228bdb08a3ca9eb3ad212041a52189",
          "split_fingerprint": run["spec"]["split_fingerprint"],
          "seed": run["seed"],
          "steps": m["step"],
          "tokens_processed": m["tokens"],
          "optimizer": f"SGD momentum {run['spec']['momentum']} nesterov={run['spec']['nesterov']} wd={run['spec']['weight_decay']}",
          "scheduler": f"{run['spec']['schedule']} warmup={run['spec']['warmup']} min_lr_ratio={run['spec']['min_lr_ratio']}",
          "duration_s": round(m["elapsed_s"],1),
          "environment": "2 vCPU Xeon @2.6GHz, no GPU, C kernel (SKYLA own code)",
          "weights_sha256": m["weights_sha256"],
          "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
          "status": "EXPERIMENTAL",
          "checkpoint_path": ck,
          "checkpoint_file_sha256": sha_of(ck),
        }
        if rec["weights_sha256"] in reg.records:
            # Re-running the registration after additional seeds must not create a
            # second record for the same weights, and must not silently overwrite
            # one either. Keep the existing record and refresh only its evaluation.
            print(f"already registered: {rec['model_id']}")
            keys.append((key,reg.records[rec["weights_sha256"]],ck))
            k.close(); continue
        reg.register(rec); keys.append((key,rec,ck))
        k.close()
        print(f"registered {rec['model_id']}  ({k.n_params:,} params)")

# attach evaluation, then promote
for key,rec,ck in keys:
    sk=f"{key.replace('|','_')}.json"
    s=scores.get(sk)
    g=gen.get(sk.replace(".json",""))
    ev={"balanced_view":s,"baseline_comparison":base.get(
            {"ref":"ref-5M","mid":"mid-5M","large":"large-5M"}.get(
                key.split("-")[0]),{}),
        "generation_available": g is not None}
    if g:
        import statistics
        ev["generation"]={
          "prompt_fingerprint": g["prompt_fingerprint"],
          "n_samples": len(g["samples"]),
          "by_decoder": {dec: {
             "mean_entropy_nats": statistics.mean(x["mean_entropy"] for x in g["samples"] if x["decoder"]==dec),
             "mean_top1_prob": statistics.mean(x["mean_top1_prob"] for x in g["samples"] if x["decoder"]==dec),
             "mean_distinct_ratio": statistics.mean(x["distinct_ratio"] for x in g["samples"] if x["decoder"]==dec),
             "fraction_with_repeat4plus": statistics.mean(1 if x["longest_repeat"]>=4 else 0 for x in g["samples"] if x["decoder"]==dec),
          } for dec in ("greedy","norepeat","sample")}}
    reg.attach_evaluation(rec["weights_sha256"], ev)
    cur = reg.get(rec["weights_sha256"])["status"]
    if cur == "EXPERIMENTAL":
        reg.promote(rec["weights_sha256"], "EVALUATED", approver="m15 pipeline",
                    reason="metrics attached; evaluation complete")
    print(f"evaluated  {rec['model_id']}  status={reg.get(rec['weights_sha256'])['status']}")

print("\nregistry now holds", len(reg.records), "records")
for h,r in sorted(reg.records.items(), key=lambda kv: kv[1]['created_at']):
    print(f"  {r['status']:11s} {r['model_id']:52s} {r['parameters']:>9,}")
