#!/bin/bash
# M19 learning-rate screening: 0.5x, 1.0x, 2.0x of the verified reference (lr=0.02).
# Short horizon (2148 steps) because screening only needs to rank candidates and expose
# instability; the winner is then confirmed at the full 8593-step horizon with 3 seeds.
# Everything except lr is pinned: same seed, data order, arch, tokenizer, corpus, ctx.
set -u
for lr in 0.01 0.02 0.04; do
  echo "=== screening lr=$lr ==="
  /tmp/env4/bin/python tools/m19_trajectory.py --tag "lr${lr}-h2148" --lr "$lr" \
      --horizon 2148 --ckpts 1074 2148 --seed 1 2>&1 | tail -6
done
echo "=== sweep complete ==="
