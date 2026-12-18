#!/bin/bash
# Serve gpt-oss-20b with vLLM on one GPU (OpenAI-compatible API on localhost:8000).
#   CUDA_VISIBLE_DEVICES=0 bash configs/serve_gptoss_vllm.sh
# Attention backend used in the study; set VLLM_ATTENTION_BACKEND to another backend if your GPU needs it.
set -euo pipefail
export VLLM_ATTENTION_BACKEND=${VLLM_ATTENTION_BACKEND:-TRITON_ATTN}
exec vllm serve "${MODEL_PATH:-openai/gpt-oss-20b}" \
  --served-model-name gpt-oss-20b --host 127.0.0.1 --port 8000 \
  --max-model-len 32768 --gpu-memory-utilization 0.90 --seed 0
