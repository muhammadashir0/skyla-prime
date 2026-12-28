"""Python bridge to the SKYLA native C kernel.

The C kernel is SKYLA's own code (`kernels/skyla_native.c`). This module is glue:
it owns the flat parameter vector, mirrors the kernel's parameter layout, and
exposes `forward` / `backward` with the same signatures as `NativeModel` so the
existing training loop can drive either implementation.

Why the layout is asserted rather than assumed
----------------------------------------------
The kernel keeps weights in one flat `double` vector, and this module decides
which slice of that vector is which tensor. If those two views disagree, training
will "work" and produce nonsense — the worst possible failure mode, because the
loss still falls. `PARAM_SPEC` below is the Python side of the contract, and
`verify_layout()` asks the kernel for its offsets and compares. A test calls it on
every configuration used, so a silent divergence cannot survive.

Fallback
--------
If the kernel cannot be built (no compiler), `available()` returns False and the
caller uses the pure-Python model. Nothing about the experiments assumes C is
present; it is a throughput facility, and the Python path remains the reference.
"""
from __future__ import annotations

import ctypes
import hashlib
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "skyla" / "native" / "kernels" / "skyla_native.c"
BUILD_DIR = ROOT / "skyla" / "native" / "kernels" / "build"
SO_NAME = "libskyla_native.so"

# which, layer, name, shape — must match setup_offsets() in the C file.
_GLOBAL = [
    (0, -1, "tok_emb", ("V", "d")),
    (1, -1, "pos_emb", ("T", "d")),
    (2, -1, "lnf_g", ("d",)),
    (3, -1, "lnf_b", ("d",)),
    (4, -1, "Whead", ("V", "d")),
    (5, -1, "bhead", ("V",)),
]
_LAYER = [
    (100, "ln1_g", ("d",)),
    (101, "ln1_b", ("d",)),
    (102, "Wqkv", ("3d", "d")),
    (103, "bqkv", ("3d",)),
    (104, "Wout", ("d", "d")),
    (105, "bout", ("d",)),
    (106, "ln2_g", ("d",)),
    (107, "ln2_b", ("d",)),
    (108, "W1", ("4d", "d")),
    (109, "b1", ("4d",)),
    (110, "W2", ("d", "4d")),
    (111, "b2", ("d",)),
]


def _dim(token: str, V: int, d: int, T: int) -> int:
    return {"V": V, "d": d, "T": T, "3d": 3 * d, "4d": 4 * d}[token]


def param_spec(V: int, d: int, L: int, T: int,
               pos_kind: int = 0) -> list[tuple[str, int, tuple[int, ...]]]:
    """(name, flat_offset, shape) in the kernel's order.

    `pos_kind` (M24) must match the kernel's POS_* layout: relative allocates a bias vector
    of 2T-1 entries, and none/rope allocate no positional parameters at all. Getting this
    wrong would silently reinterpret every subsequent parameter, so the kernel and this
    function are kept in step deliberately and tested against each other.
    """
    spec: list[tuple[str, int, tuple[int, ...]]] = []
    off = 0
    for _which, _layer, name, shape in _GLOBAL:
        if name == "pos_emb" and pos_kind != 0:
            continue                      # none / relative / rope carry no absolute table
        dims = tuple(_dim(s, V, d, T) for s in shape)
        n = 1
        for x in dims:
            n *= x
        spec.append((name, off, dims))
        off += n
        if name == "tok_emb" and pos_kind == 2:
            # relative bias: 2T-1 learned scalars, inserted exactly where the kernel puts them
            spec.append(("rel_bias", off, (2 * T - 1,)))
            off += 2 * T - 1
    for l in range(L):
        for _which, name, shape in _LAYER:
            dims = tuple(_dim(s, V, d, T) for s in shape)
            n = 1
            for x in dims:
                n *= x
            spec.append((f"l{l}.{name}", off, dims))
            off += n
    return spec


def total_params(V: int, d: int, L: int, T: int, pos_kind: int = 0) -> int:
    return sum(int(_prod(s)) for _n, _o, s in param_spec(V, d, L, T, pos_kind))


def _prod(shape) -> int:
    n = 1
    for x in shape:
        n *= x
    return n


class KernelUnavailable(RuntimeError):
    pass


_lib = None
_lib_path: Path | None = None


def build(force: bool = False) -> Path:
    """Compile the kernel. Returns the .so path. Raises if the compiler fails."""
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    out = BUILD_DIR / SO_NAME
    if out.exists() and not force:
        if out.stat().st_mtime >= SRC.stat().st_mtime:
            return out
    cc = os.environ.get("CC") or "gcc"
    cmd = [cc, "-O3", "-march=native", "-funroll-loops", "-fopenmp", "-fPIC", "-shared", 
           "-march=native", "-o", str(out), str(SRC), "-lm"]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise KernelUnavailable(
            f"kernel build failed ({cc}):\n{proc.stderr[-2000:]}")
    return out


def available() -> bool:
    try:
        build()
    except (KernelUnavailable, OSError):
        return False
    return True


def load():
    """Load (building if needed) and return the ctypes library."""
    global _lib, _lib_path
    if _lib is not None:
        return _lib
    path = build()
    lib = ctypes.CDLL(str(path))
    lib.nlp_create.restype = ctypes.c_void_p
    lib.nlp_create.argtypes = [ctypes.c_int] * 4
    # M24: positional schemes (see POS_* in skyla_native.c).
    if hasattr(lib, "nlp_create_pos"):
        lib.nlp_create_pos.restype = ctypes.c_void_p
        lib.nlp_create_pos.argtypes = [ctypes.c_int] * 5
    lib.nlp_destroy.argtypes = [ctypes.c_void_p]
    lib.nlp_num_params.restype = ctypes.c_int
    lib.nlp_num_params.argtypes = [ctypes.c_void_p]
    lib.nlp_ctx.restype = ctypes.c_int
    lib.nlp_ctx.argtypes = [ctypes.c_void_p]
    lib.nlp_d_model.restype = ctypes.c_int
    lib.nlp_d_model.argtypes = [ctypes.c_void_p]
    lib.nlp_param_offset.restype = ctypes.c_int
    lib.nlp_param_offset.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    dp = ctypes.POINTER(ctypes.c_double)
    ip = ctypes.POINTER(ctypes.c_int)
    lib.nlp_forward.restype = ctypes.c_double
    lib.nlp_forward.argtypes = [ctypes.c_void_p, dp, ip, ctypes.c_int, dp, ip]
    lib.nlp_backward.restype = ctypes.c_double
    lib.nlp_backward.argtypes = [ctypes.c_void_p, dp, dp, ip, ctypes.c_int, ip,
                                 ctypes.c_double]
    lib.nlp_zero_grad.argtypes = [ctypes.c_void_p, dp]
    # M24: optional per-position loss mask. Present in kernels built from this source;
    # guarded so an older .so still loads (forward/backward simply expose no mask).
    if hasattr(lib, "nlp_forward_masked"):
        lib.nlp_forward_masked.restype = ctypes.c_double
        lib.nlp_forward_masked.argtypes = [ctypes.c_void_p, dp, ip, ctypes.c_int, ip, dp]
        lib.nlp_backward_masked.restype = ctypes.c_double
        lib.nlp_backward_masked.argtypes = [ctypes.c_void_p, dp, dp, ip, ctypes.c_int, ip,
                                            ctypes.c_double, dp]
    lib.nlp_eval_loss.restype = ctypes.c_double
    lib.nlp_eval_loss.argtypes = [ctypes.c_void_p, dp, ip, ctypes.c_int, ip]
    _lib = lib
    _lib_path = path
    return lib


def verify_layout(V: int, d: int, L: int, T: int) -> None:
    """Assert the kernel's parameter offsets match `param_spec` exactly."""
    lib = load()
    handle = lib.nlp_create(V, d, L, T)
    if not handle:
        raise KernelUnavailable("nlp_create returned NULL")
    try:
        if lib.nlp_num_params(handle) != total_params(V, d, L, T):
            raise AssertionError(
                f"parameter count mismatch: kernel {lib.nlp_num_params(handle)} "
                f"!= python {total_params(V, d, L, T)}")
        for name, off, shape in param_spec(V, d, L, T):
            if name.startswith("l") and "." in name:
                layer = int(name[1:name.index(".")])
                base = name[name.index(".") + 1:]
                which = {n: w for w, n, _s in _LAYER}[base]
            else:
                layer = -1
                which = {n: w for w, _l, n, _s in _GLOBAL}[name]
            got = lib.nlp_param_offset(handle, which, layer)
            if got != off:
                raise AssertionError(
                    f"offset mismatch for {name}: kernel {got} != python {off}")
    finally:
        lib.nlp_destroy(handle)


class NativeKernel:
    """A model handle over a flat parameter vector."""

    # M24: positional scheme selector.
    POS_ABSOLUTE, POS_NONE, POS_RELATIVE, POS_ROPE = 0, 1, 2, 3
    POS_NAMES = {"absolute": 0, "none": 1, "relative": 2, "rope": 3}

    def __init__(self, V: int, d: int, L: int, T: int, pos: str = "absolute"):
        self.lib = load()
        self.V, self.d, self.L, self.T = V, d, L, T
        if pos not in self.POS_NAMES:
            raise ValueError(f"unknown positional scheme {pos!r}; "
                             f"expected one of {sorted(self.POS_NAMES)}")
        self.pos = pos
        self.pos_kind = self.POS_NAMES[pos]
        # Parameter layout depends on the scheme (relative adds a bias vector, none/rope
        # drop the absolute table), so the spec must be built with the scheme in hand.
        self.spec = param_spec(V, d, L, T, pos_kind=self.pos_kind)
        self.n_params = total_params(V, d, L, T, pos_kind=self.pos_kind)
        if hasattr(self.lib, "nlp_create_pos"):
            handle = self.lib.nlp_create_pos(V, d, L, T, self.pos_kind)
        else:
            if self.pos_kind != 0:
                raise KernelUnavailable("kernel build lacks nlp_create_pos; rebuild it")
            handle = self.lib.nlp_create(V, d, L, T)
        if not handle:
            raise KernelUnavailable("nlp_create returned NULL")
        self._handle = ctypes.c_void_p(handle)
        self.params = (ctypes.c_double * self.n_params)()
        self.grad = (ctypes.c_double * self.n_params)()
        # The kernel's backward reads caches written by forward. Using a stale
        # cache would produce plausible-looking but wrong gradients and a loss
        # curve that still descends, so the pairing is enforced rather than
        # documented. Set by forward(), consumed by backward().
        self._pending: tuple[tuple[int, ...], tuple[int, ...]] | None = None

    # -- lifetime
    def close(self) -> None:
        if getattr(self, "_handle", None):
            self.lib.nlp_destroy(self._handle)
            self._handle = None

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass

    # -- views
    def block(self, name: str) -> tuple[int, tuple[int, ...]]:
        for n, off, shape in self.spec:
            if n == name:
                return off, shape
        raise KeyError(name)

    def get(self, name: str) -> list[float]:
        off, shape = self.block(name)
        n = _prod(shape)
        return list(self.params[off:off + n])

    def set(self, name: str, values: list[float]) -> None:
        off, shape = self.block(name)
        n = _prod(shape)
        if len(values) != n:
            raise ValueError(f"{name}: expected {n} values, got {len(values)}")
        for i, v in enumerate(values):
            self.params[off + i] = v

    # -- computation
    def forward(self, tokens: list[int], targets: list[int] | None = None,
                want_logits: bool = True, loss_weights: list[float] | None = None):
        """Forward pass. `loss_weights` (M24) weights each position's loss.

        Weights are normalised, so the loss is sum_t w_t*CE_t / sum_t w_t. Passing None is
        bit-identical to the pre-M24 behaviour (a plain mean over positions). This exists
        because the kernel previously had no way to express a masked objective: on a
        retrieval example the only informative position was 1/6 of the loss.
        """
        T = len(tokens)
        # M26: the kernel returns -1.0 when T > ctx and leaves the logits buffer untouched.
        # Callers then read stale memory and the process can segfault (it did, in the first
        # M26 curriculum run, on a 19-token induction sequence with ctx=16). Raise instead.
        if T > self.T:
            raise ValueError(
                f"forward(): {T} tokens exceeds the model's context {self.T}; "
                "build the kernel with a larger ctx or shorten the sequence")
        if loss_weights is not None and len(loss_weights) != T:
            raise ValueError(
                f"forward(): {T} tokens but {len(loss_weights)} loss weights")
        # M22: length guard. `(ctypes.c_int * T)(*targets)` silently truncates or
        # reads past the end when len(targets) != T, so a caller that passed one target
        # for a k-token sequence got a meaningless loss with no error -- which is exactly
        # what happened in my first context-utilisation probe (it reported NLL rising
        # with prefix length, i.e. the opposite of the truth).
        if targets is not None and len(targets) != T:
            raise ValueError(
                f"forward(): {T} tokens but {len(targets)} targets; they must align "
                "one-to-one (target[i] is the token to predict at position i)")
        ip = (ctypes.c_int * T)(*tokens)
        tp = (ctypes.c_int * T)(*targets) if targets else None
        lp = (ctypes.c_double * ((T * self.V) if want_logits else 1))()
        wp = (ctypes.c_double * T)(*loss_weights) if loss_weights is not None else None
        if wp is not None and hasattr(self.lib, "nlp_forward_masked"):
            loss = self.lib.nlp_forward_masked(self._handle, self.params, ip, T,
                                               tp, wp)
        else:
            loss = self.lib.nlp_forward(self._handle, self.params, ip, T,
                                        lp if want_logits else None, tp)
        if wp is not None:
            # masked entry point does not fill the logits buffer; refill if wanted
            if want_logits:
                self.lib.nlp_forward(self._handle, self.params, ip, T, lp, tp)
        if targets is not None:
            self._pending = (tuple(tokens), tuple(targets), tuple(loss_weights)
                             if loss_weights is not None else None)
        else:
            self._pending = None
        if targets is None:
            return [lp[t * self.V:(t + 1) * self.V] for t in range(T)] if want_logits else None
        return loss

    def backward(self, tokens: list[int], targets: list[int],
                 scale: float = 1.0, loss_weights: list[float] | None = None) -> float:
        # M26: length first. An over-long sequence can never have a valid cache, so this is
        # more informative than the cache-pairing error it would otherwise raise.
        if len(tokens) > self.T:
            raise ValueError(
                f"backward(): {len(tokens)} tokens exceeds the model's context {self.T}")
        if self._pending is None:
            raise RuntimeError(
                "backward() requires a preceding forward() with targets; the "
                "kernel backpropagates through the forward caches and would "
                "otherwise use stale activations")
        want = (tuple(tokens), tuple(targets),
                tuple(loss_weights) if loss_weights is not None else None)
        if self._pending != want:
            raise RuntimeError(
                "backward() arguments differ from the preceding forward(); "
                "the caches belong to a different input")
        self._pending = None
        T = len(tokens)
        ip = (ctypes.c_int * T)(*tokens)
        tp = (ctypes.c_int * T)(*targets)
        wp = (ctypes.c_double * T)(*loss_weights) if loss_weights is not None else None
        if wp is not None and hasattr(self.lib, "nlp_backward_masked"):
            return self.lib.nlp_backward_masked(self._handle, self.params, self.grad,
                                                ip, T, tp, scale, wp)
        return self.lib.nlp_backward(self._handle, self.params, self.grad, ip, T,
                                     tp, scale)

    def zero_grad(self) -> None:
        self.lib.nlp_zero_grad(self._handle, self.grad)

    def grad_block(self, name: str) -> list[float]:
        off, shape = self.block(name)
        return list(self.grad[off:off + _prod(shape)])

    def eval_loss(self, tokens: list[int], targets: list[int]) -> float:
        T = len(tokens)
        ip = (ctypes.c_int * T)(*tokens)
        tp = (ctypes.c_int * T)(*targets)
        return self.lib.nlp_eval_loss(self._handle, self.params, ip, T, tp)

    def weights_sha256(self) -> str:
        h = hashlib.sha256()
        h.update(self.params)
        return h.hexdigest()


def status() -> dict:
    """What the kernel layer can do in this environment, for the report."""
    info = {"source": str(SRC), "src_sha256": None, "built": False,
            "compiler": None, "error": None, "path": None}
    if SRC.exists():
        info["src_sha256"] = hashlib.sha256(SRC.read_bytes()).hexdigest()
    cc = os.environ.get("CC") or "gcc"
    try:
        v = subprocess.run([cc, "--version"], capture_output=True, text=True,
                           timeout=10)
        info["compiler"] = v.stdout.splitlines()[0] if v.returncode == 0 else None
    except Exception as exc:
        info["error"] = str(exc)
    try:
        p = build()
        info["built"] = True
        info["path"] = str(p)
        info["library_sha256"] = hashlib.sha256(p.read_bytes()).hexdigest()
    except Exception as exc:
        info["error"] = str(exc)
    return info
