set -e
cd /home/user/skyla-prime
export OMP_NUM_THREADS=2
for ck in \
  benchmarks/m15/runs/ref-s1-5000k/ckpt-5000000.json \
  benchmarks/m15/runs/mid-s1-5000k/ckpt-5000000.json \
  benchmarks/m15/runs/large-s1-5000k/ckpt-5000000.json \
  benchmarks/m15/runs/ref-s1-5000k/ckpt-614400.json ; do
  name=$(echo $ck | sed 's#benchmarks/m15/runs/##; s#/#_#g; s#\.json##')
  echo "=== $name ==="
  /tmp/env4/bin/python -u tools/m15_generate.py --checkpoint $ck \
    --out benchmarks/m15/generation/$name.json --tokens 60
done
echo GEN_DONE
