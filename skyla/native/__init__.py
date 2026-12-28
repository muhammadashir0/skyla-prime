"""SKYLA native generative model (M14).

A from-scratch decoder-only transformer: own tokenizer, own architecture, own
training loop, own checkpoint format, own inference runtime. No pretrained
weights, no third-party inference engine, no distillation.

Deliberately isolated from ``skyla.knowledge``. The production knowledge engine
is frozen for M14 and nothing here reads or writes its behaviour. The only
coupling is one-directional: the data pipeline *reads* corpus text and refuses
quarantined paths.

Modules
-------
tokenizer   byte-level BPE, trained from scratch (``nvtok-v1``)
data        document-level splits, duplicate and leakage detection, manifest
model       transformer definition, forward and backward, from scratch
train       training loop, optimizer, schedule, checkpointing
generate    inference from a saved checkpoint
"""
