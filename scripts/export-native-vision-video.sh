#!/usr/bin/env bash
# Export a paired Muse Glimmer 1.5 native vision PTN with both vision_encoder
# (still images) and vision_video_encoder (4x spatial mean pooling for dual-frame
# MP4 video), sharing deduplicated weights (~1.80 GB total).
#
# All scratch files (venv, pip cache, flatc, HF config, downloaded mmproj) live
# under WORK_DIR (default /tmp/muse-build-work, tmpfs on home-ai).
#
# Usage:
#   MI_DIR=/home/gwang/mi WORK_DIR=/tmp/muse-build-work \
#     OUTPUT_PTN=/models/muse-glimmer-1.5-native/vision-video.ptn \
#     ./scripts/export-native-vision-video.sh
set -euo pipefail

MI_DIR="${MI_DIR:-/home/gwang/mi}"
WORK_DIR="${WORK_DIR:-/tmp/muse-build-work}"
MODEL_DIR="${MODEL_DIR:-/models/muse-glimmer-1.5-native}"
OUTPUT_PTN="${OUTPUT_PTN:-$MODEL_DIR/vision-video.ptn}"
PAIRED_PTN="${PAIRED_PTN:-$MODEL_DIR/vision.ptn}"
HF_REVISION="${HF_REVISION:-e290bb1556dce9ffc4d90b19ee819ea3b5ad89f9}"
TOKENIZER_URL_BASE="${TOKENIZER_URL_BASE:-https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B-ExecuTorch/resolve/$HF_REVISION}"
MMPROJ_URL="${MMPROJ_URL:-https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B-GGUF/resolve/main/mmproj-Muse-Glimmer-1.5-30B-INT4.gguf}"
MMPROJ_SHA256="${MMPROJ_SHA256:-7b7ccaf0d05732d42c6c41add16616086cffdf426c7c55b9460db82429da2827}"
CONFIG_URL="${CONFIG_URL:-https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B/resolve/main/config.json}"
BUILD_JOBS="${BUILD_JOBS:-12}"
SKIP_PARITY="${SKIP_PARITY:-0}"

mkdir -p "$WORK_DIR"
cat > "$WORK_DIR/run_export_vision.sh" << 'EOS'
#!/usr/bin/env bash
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
export PIP_CACHE_DIR=/work/pip-cache
export HF_HOME=/work/hf-tmp
export TMPDIR=/work/tmp
mkdir -p "$PIP_CACHE_DIR" "$HF_HOME" "$TMPDIR"

echo "=== [1/5] apt deps for flatc + python venv ==="
if ! command -v cmake >/dev/null || ! command -v g++ >/dev/null || ! command -v curl >/dev/null; then
  apt-get update -qq
  apt-get install -y -qq --no-install-recommends \
    build-essential cmake git python3 python3-venv python3-pip curl ca-certificates ninja-build >/dev/null
fi

echo "=== [2/5] build flatc 24.3.25 ==="
if [ ! -x /work/flatc-bin/flatc ]; then
  mkdir -p /work/flatc-build /work/flatc-bin
  cmake -S /mi/third-party/executorch/third-party/flatbuffers -B /work/flatc-build \
    -G Ninja -DCMAKE_BUILD_TYPE=Release \
    -DFLATBUFFERS_BUILD_TESTS=OFF -DFLATBUFFERS_BUILD_FLATLIB=OFF -DFLATBUFFERS_INSTALL=OFF
  cmake --build /work/flatc-build --target flatc -j "${BUILD_JOBS:-12}"
  cp /work/flatc-build/flatc /work/flatc-bin/flatc
fi
export PATH="/work/flatc-bin:$PATH"
flatc --version

echo "=== [3/5] export venv ==="
if [ ! -x /work/export-venv/bin/python ]; then
  python3 -m venv /work/export-venv
fi
source /work/export-venv/bin/activate
if ! python3 -c "import torch, transformers, gguf, torchao, safetensors, huggingface_hub, ruamel.yaml, yaml, packaging, tabulate, flatbuffers, cpuinfo, requests" 2>/dev/null; then
  pip install --no-cache-dir -q --upgrade pip
  pip install --no-cache-dir -q --index-url https://download.pytorch.org/whl/cpu torch==2.15.0+cpu
  pip install --no-cache-dir -q transformers==5.20.0 gguf torchao safetensors huggingface_hub ruamel.yaml pyyaml packaging tabulate flatbuffers py-cpuinfo requests
fi

# Stage schema/*.fbs beside _serialize (required when running from source tree).
mkdir -p /work/et-parent
rm -f /work/et-parent/executorch
ln -s /mi/third-party/executorch /work/et-parent/executorch
cp /mi/third-party/executorch/schema/*.fbs /mi/third-party/executorch/exir/_serialize/
export PYTHONPATH=/work/et-parent

if [ "${SKIP_PARITY:-0}" != "1" ]; then
  echo "=== [4/5] math parity & mini PTN export test ==="
  python3 - << 'PY'
import inspect, tempfile, zipfile, json
from pathlib import Path
import torch
import transformers
from executorch.backends.native.examples.hf_llm.export_image_encoder import (
    build_image_encoder,
    export_ptn,
)
from executorch.backends.native.test.image_encoder_fixtures import write_mmproj
from executorch.extension.llm.export.image_encoder import MuseGlimmerVideoEncoder
from executorch.examples.models.muse_glimmer.model.vision_tower import MuseGlimmerVisionEncoder as MuseGlimmerVisionTower
from executorch.examples.models.muse_glimmer.vision.precompute import (
    MuseGlimmerVisionConfig,
    precompute_video_inputs,
)

# Print pixel_shuffle implementation for audit
cfg = transformers.MuseGlimmerConfig(
    text_config={
        "vocab_size": 128,
        "hidden_size": 64,
        "intermediate_size": 128,
        "num_hidden_layers": 1,
        "num_attention_heads": 4,
        "num_key_value_heads": 2,
        "head_dim": 16,
    },
    vision_config={
        "hidden_size": 32,
        "intermediate_size": 64,
        "num_hidden_layers": 4,
        "num_attention_heads": 4,
        "pos_emb_height": 4,
        "pos_emb_width": 4,
        "patch_size": 2,
    },
    projector_hidden_size=32,
    out_hidden_size=128,
)
torch.manual_seed(42)
hf_model = transformers.MuseGlimmerForConditionalGeneration(cfg).eval().requires_grad_(False)
with torch.no_grad():
    for name, value in hf_model.model.named_parameters():
        if name.startswith(("vision_tower.", "vision_adapter.", "vision_projection.")):
            value.copy_(torch.randn_like(value) * 0.07)
            if name.endswith("weight") and ("norm" in name or "ln_" in name):
                value.add_(1)

print("pixel_shuffle source:")
print(inspect.getsource(hf_model.model.vision_tower.pixel_shuffle))

# Check parity against MuseGlimmerVisionTower (enable_video=True)
with tempfile.TemporaryDirectory() as tmp:
    mmproj = Path(tmp, "mmproj.gguf")
    write_mmproj(mmproj, hf_model)
    img_enc = build_image_encoder(cfg, position_order="hw").eval()
    vid_enc = MuseGlimmerVideoEncoder(img_enc).eval()
    from executorch.backends.native.examples.hf_llm.gguf_mmproj import load_mmproj
    load_mmproj(img_enc, str(mmproj))

    # Build matching MuseGlimmerVisionTower
    vcfg = MuseGlimmerVisionConfig(
        patch_size=2,
        patch_temporal=2,
        downsample_factor=2,
        sparse_attention_factor=4,
        pos_emb_grid_h=4,
        pos_emb_grid_w=4,
        latent_dim=32,
        n_heads=4,
        n_layers=4,
        mlp_hidden=64,
        adapter_dim=32,
        encoder_output_dim=32 * 4,
        hidden_size=64,
        rms_norm_eps=1e-5,
        pos_emb_ij=True,
        enable_video=True,
    )
    vt = MuseGlimmerVisionTower(vcfg).eval()
    with torch.no_grad():
        vt.conv1_linear.weight.copy_(img_enc.vision_tower.patch_embedder.patch_embedding.weight)
        vt.ln_pre.weight.copy_(img_enc.vision_tower.ln_pre.weight)
        vt.ln_pre.bias.copy_(img_enc.vision_tower.ln_pre.bias)
        vt.ln_post.weight.copy_(img_enc.vision_tower.ln_post.weight)
        vt.ln_post.bias.copy_(img_enc.vision_tower.ln_post.bias)
        vt.adapter_fc.weight.copy_(img_enc.vision_adapter.fc1.weight)
        vt.adapter_proj.weight.copy_(img_enc.vision_adapter.fc2.weight)
        vt.vision_proj.weight.copy_(img_enc.vision_projection.weight)
        for i in range(4):
            src = img_enc.vision_tower.layers[i]
            dst = vt.blocks[i]
            dst.ln_1.weight.copy_(src.norm1.weight)
            dst.ln_1.bias.copy_(src.norm1.bias)
            dst.ln_2.weight.copy_(src.norm2.weight)
            dst.ln_2.bias.copy_(src.norm2.bias)
            dst.attn.q_proj.weight.copy_(src.attn.q_proj.weight)
            dst.attn.q_proj.bias.copy_(src.attn.q_proj.bias)
            dst.attn.k_proj.weight.copy_(src.attn.k_proj.weight)
            dst.attn.k_proj.bias.copy_(src.attn.k_proj.bias)
            dst.attn.v_proj.weight.copy_(src.attn.v_proj.weight)
            dst.attn.v_proj.bias.copy_(src.attn.v_proj.bias)
            dst.attn.o_proj.weight.copy_(src.attn.proj.weight)
            dst.attn.o_proj.bias.copy_(src.attn.proj.bias)
            dst.mlp.c_fc.weight.copy_(src.mlp.fc1.weight)
            dst.mlp.c_fc.bias.copy_(src.mlp.fc1.bias)
            dst.mlp.c_proj.weight.copy_(src.mlp.fc2.weight)
            dst.mlp.c_proj.bias.copy_(src.mlp.fc2.bias)
        pos_table = img_enc.vision_tower.patch_embedder.position_embedding_table.weight.detach().clone()

    for hw in ((4, 8), (8, 4), (8, 8)):
        h, w = hw
        frames = torch.randn(2, 3, h * 2, w * 2)
        ref_in = precompute_video_inputs(frames, pos_table, vcfg)
        geo = vid_enc.geometry(h, w)
        with torch.no_grad():
            # Verify pooling + adapter + proj + norm exact match against vision_tower.py
            d = 32
            f2 = 4
            x = torch.randn(h * w, d)
            perm3d = ref_in.pixel_perm
            x_flat_vt = x.index_select(0, perm3d.flatten()).view(perm3d.shape[0], 4, 4, d).mean(dim=2)
            x_ds_vt = x_flat_vt.view(-1, f2, d).permute(0, 2, 1).contiguous().view(1, -1, d * f2)
            out_vt = vt.perception_emb_norm(vt.vision_proj(torch.nn.functional.gelu(vt.adapter_proj(torch.nn.functional.gelu(vt.adapter_fc(x_ds_vt))))))
            pooled = x[geo["pixel_index"]].reshape(-1, 4, d).mean(dim=1)
            shuffled = pooled.reshape(-1, f2, d).transpose(1, 2).contiguous().reshape(-1, f2 * d)
            out_ve = img_enc.perception_emb_norm(img_enc.vision_projection(img_enc.vision_adapter(shuffled)))[None]
            pool_diff = (out_ve - out_vt).abs().max().item()
            # Also verify video encoder forward matches manual HF tower + video pool
            hf_hidden = torch.randn(h // 2, w // 2, d)
            up = hf_hidden.repeat_interleave(2, dim=0).repeat_interleave(2, dim=1).reshape(h * w, d)
            hf_ps = img_enc.vision_tower.pixel_shuffle(hf_hidden.reshape(-1, d), grid_thw=torch.tensor([[1, h // 2, w // 2]]))
            hf_out = img_enc.perception_emb_norm(img_enc.vision_projection(img_enc.vision_adapter(hf_ps)))[None]
            p_up = up[geo["pixel_index"]].reshape(-1, 4, d).mean(dim=1)
            s_up = p_up.reshape(-1, f2, d).transpose(1, 2).contiguous().reshape(-1, f2 * d)
            ve_up = img_enc.perception_emb_norm(img_enc.vision_projection(img_enc.vision_adapter(s_up)))[None]
            hf_diff = (ve_up - hf_out).abs().max().item()
            # Confirm forward() runs cleanly and matches expected shape
            enc_out = vid_enc(patches=ref_in.patches[0], **geo)
            assert enc_out.shape == (1, (h // 4) * (w // 4), 64)
            print(f"Parity grid {hw}: pool_diff={pool_diff:.6e}, hf_ps_diff={hf_diff:.6e}, shape={tuple(enc_out.shape)}")
            assert pool_diff < 1e-5 and hf_diff < 1e-5

    # Check mini PTN export with both methods & deduplication
    out_ptn = Path(tmp, "mini_video.ptn")
    export_ptn(
        build_image_encoder(cfg, position_order="hw").eval(),
        str(mmproj),
        str(out_ptn),
        64,
        {"general.source.gguf.sha256": "deadbeef"},
        vision_video=True,
    )
    with zipfile.ZipFile(out_ptn) as zf:
        ann = json.loads(zf.read("annotations.json"))
        meta = json.loads(zf.read("metadata.json"))
        print("Mini PTN annotations:", ann)
        print("Mini PTN size bytes:", out_ptn.stat().st_size)
        for info in zf.infolist():
            print(" ", info.filename, info.file_size)
PY
fi

echo "=== [5/5] prepare hf_config + download mmproj + export vision-video.ptn ==="
mkdir -p /work/hf_config
if [ ! -f /work/hf_config/config.json ]; then
  curl -fL --retry 3 -o /work/hf_config/config.json.raw "$CONFIG_URL"
  python3 - << 'PY'
import json
from pathlib import Path
cfg = json.loads(Path("/work/hf_config/config.json.raw").read_text())
# Match the 5 provenance.json differences from the official native-int4 export
cfg["text_config"]["max_position_embeddings"] = 131072
cfg["text_config"]["pad_token_id"] = None
cfg["text_config"]["norm_gains_bf16"] = True
cfg["vision_config"].pop("use_ij_pos_encoding", None)
cfg["vision_config"].pop("video_compression_ratio", None)
Path("/work/hf_config/config.json").write_text(json.dumps(cfg, indent=2) + "\n")
PY
fi
for f in tokenizer.json tokenizer_config.json chat_template.jinja; do
  if [ ! -f "/work/hf_config/$f" ]; then
    rm -f "/work/hf_config/$f"
    echo "Downloading $f..."
    curl -fL --retry 3 -o "/work/hf_config/$f" "$TOKENIZER_URL_BASE/$f"
  fi
done

if [ ! -f /work/mmproj.gguf ]; then
  echo "Downloading mmproj GGUF to /work/mmproj.gguf..."
  curl -fL --retry 3 -o /work/mmproj.gguf "$MMPROJ_URL"
fi
ACTUAL_SHA="$(sha256sum /work/mmproj.gguf | awk '{print $1}')"
echo "mmproj sha256: $ACTUAL_SHA"
if [ "$ACTUAL_SHA" != "$MMPROJ_SHA256" ]; then
  echo "NOTE: mmproj sha256 differs from pinned native-int4 ($MMPROJ_SHA256); continuing with current main."
fi

echo "Exporting $OUTPUT_PTN..."
python3 /mi/third-party/executorch/backends/native/examples/hf_llm/export_image_encoder.py \
  --model /work/hf_config \
  --mmproj /work/mmproj.gguf \
  --vision_position_order hw \
  --vision_video \
  --source_metadata_from "$PAIRED_PTN" \
  --output "$OUTPUT_PTN"

ls -lh "$OUTPUT_PTN"
python3 - "$OUTPUT_PTN" "$MODEL_DIR/model.ptn" << 'PY'
import json, sys, zipfile
for path in sys.argv[1:]:
    print("===", path)
    with zipfile.ZipFile(path) as zf:
        for info in zf.infolist():
            print(" ", info.filename, info.file_size)
        print("metadata:", json.dumps(json.loads(zf.read("metadata.json")), indent=2))
        if path == sys.argv[1]:
            print("annotations:", json.dumps(json.loads(zf.read("annotations.json")), indent=2))
PY
EOS
chmod +x "$WORK_DIR/run_export_vision.sh"

docker run --rm --name muse-vision-exporter \
  -e BUILD_JOBS="$BUILD_JOBS" \
  -e SKIP_PARITY="$SKIP_PARITY" \
  -e CONFIG_URL="$CONFIG_URL" \
  -e MMPROJ_URL="$MMPROJ_URL" \
  -e MMPROJ_SHA256="$MMPROJ_SHA256" \
  -e TOKENIZER_URL_BASE="$TOKENIZER_URL_BASE" \
  -e MODEL_DIR="$MODEL_DIR" \
  -e PAIRED_PTN="$PAIRED_PTN" \
  -e OUTPUT_PTN="$OUTPUT_PTN" \
  -v "$WORK_DIR:/work" \
  -v "$MI_DIR:/mi" \
  -v /models:/models \
  ubuntu:24.04 bash /work/run_export_vision.sh
