#!/bin/sh
# Prototype wrapper for the ROCm worker binary.
# Installed in the image as
#   .../_native/muse_glimmer_batching_worker
# with the real binary renamed to muse_glimmer_batching_worker.real beside it.
# Pre-sizes the off-graph KV pool to the full 131072-row context so the default
# geometric reallocation path (old + new storage alive together, plus the
# compute-buffer + 512 MiB headroom) cannot wedge at 32k/64k rows.
# Combined with the all-layer Q4_1 KV patch (52/52 layers) this lets a full
# Glimmer 1.5 stack (vision + draft loaded) serve a 129,943-token prompt on the
# 24 GB RX 7900 XTX.  Dockerfile equivalent:
#   RUN cd .../_native && mv muse_glimmer_batching_worker muse_glimmer_batching_worker.real && \
#       printf '%s\n' '#!/bin/sh' 'exec "$(dirname "$0")"/muse_glimmer_batching_worker.real --offgraph_initial_capacity=131072 "$@"' \
#         > muse_glimmer_batching_worker && chmod +x muse_glimmer_batching_worker
exec "$(dirname "$0")"/muse_glimmer_batching_worker.real --offgraph_initial_capacity=131072 "$@"
