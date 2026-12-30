#!/bin/bash
#
# Copy or download the test data into data/, for example on a login node before
# the first run: Tiny ImageNet, torchvision's weights and the Hugging Face
# repositories. Skips what is there. A token for gated repositories can be in
# HF_TOKEN in .env.
#
# Usage:
#   scripts/prepare_data.sh <SIF file> [--dry-run] [<item> ...]
#
# Items: imagenet, torchvision and the repositories below; all by default.
# --dry-run only shows what would be done.

set -eo pipefail

# Hugging Face repositories with options for "hf download", after the tests
# that use them. Weight formats the tests don't load are left out.
REPOSITORIES='
# accelerate-big-model-inference
facebook/opt-30b --exclude tf_model* --exclude flax_model*
# bitsandbytes-inference-int8, transformers-inference
LumiOpen/Llama-Poro-2-8B-base --exclude *.bin
# bitsandbytes-inference, vllm-bench-single-gpu-llama31-8b
unsloth/Meta-Llama-3.1-8B
# peft-alora-finetuning
mistralai/Mistral-7B-Instruct-v0.3 --exclude consolidated.safetensors
Lots-of-LoRAs/task1660_super_glue_question_generation --repo-type dataset
# vllm-bench-full-node-gpt-oss-120b
openai/gpt-oss-120b --exclude original/* --exclude metal/*
# vllm-bench-two-gpu-gemma4-26b-a4b
google/gemma-4-26B-A4B-it
# vllm-bench-multi-node-qwen3-235b-a22b
Qwen/Qwen3-235B-A22B-Instruct-2507
'

# The Tiny ImageNet data of the PyTorch tests, in HDF5 format on LUMI. On
# other systems, see the README.
IMAGENET_SOURCE=/appl/local/training/LUMI-AI-Guide/tiny-imagenet-dataset.hdf5
IMAGENET_TARGET=benchmarks/pytorch/train_images.hdf5

if [[ $# -lt 1 ]]; then
    echo "Usage: $0 <SIF file> [--dry-run] [<item> ...]" >&2
    exit 1
fi
SIF_PATH=$(realpath -s "$1")
shift
if [[ ! -f $SIF_PATH ]]; then
    echo "$0: SIF file not found: $SIF_PATH" >&2
    exit 1
fi

DRY_RUN=
WANTED=()
for arg in "$@"; do
    if [[ $arg == --dry-run ]]; then
        DRY_RUN=--dry-run
    else
        WANTED+=("$arg")
    fi
done
KNOWN=$(printf 'imagenet\ntorchvision\n'; grep -v -E '^(#|$)' <<< "$REPOSITORIES" | cut -d' ' -f1)
for item in "${WANTED[@]}"; do
    if ! grep -qxF "$item" <<< "$KNOWN"; then
        echo "$0: unknown item: $item" >&2
        exit 1
    fi
done

# Whether to prepare the item: all without items, else the items given
wanted() {
    [[ ${#WANTED[@]} -eq 0 ]] || printf '%s\n' "${WANTED[@]}" | grep -qxF "$1"
}

cd "$(dirname "$(realpath "$0")")/.."
if [[ -f .env ]]; then
    source .env
fi
# HF_HOME, TORCH_HOME, and $HOME not mounted
source scripts/container_env.sh "$(basename "$(realpath "$SIF_PATH")" .sif)"

if wanted imagenet; then
    echo "== imagenet"
    if [[ -f $IMAGENET_TARGET ]]; then
        echo "$IMAGENET_TARGET is already there"
    elif [[ ! -f $IMAGENET_SOURCE ]]; then
        echo "$IMAGENET_SOURCE not found, see the README for creating $IMAGENET_TARGET" >&2
    elif [[ -n $DRY_RUN ]]; then
        echo "Would copy $IMAGENET_SOURCE to $IMAGENET_TARGET"
    else
        # To a temporary file first, so that an interrupted copy isn't used
        cp $IMAGENET_SOURCE $IMAGENET_TARGET.tmp
        mv $IMAGENET_TARGET.tmp $IMAGENET_TARGET
    fi
fi

if wanted torchvision; then
    echo "== torchvision"
    # The ViT-B/16 weights of vit_b_16(weights="DEFAULT") in the PyTorch tests,
    # in the cache file that get_state_dict uses
    singularity exec -B $PWD $SIF_PATH python3 -c "
import os
import sys
import torch
from torchvision.models import ViT_B_16_Weights
weights = ViT_B_16_Weights.DEFAULT
path = os.path.join(torch.hub.get_dir(), 'checkpoints', os.path.basename(weights.url))
if os.path.exists(path):
    print(os.path.relpath(path), 'is already there')
elif sys.argv[1:] == ['--dry-run']:
    print('Would download', weights.url)
else:
    weights.get_state_dict(progress=False)
" $DRY_RUN < /dev/null
fi

# The patterns are for hf download, not for the shell
set -f
while read -r repo options; do
    if [[ -z $repo || $repo == \#* ]] || ! wanted "$repo"; then
        continue
    fi
    echo "== $repo"
    singularity exec -B $PWD $SIF_PATH hf download $repo $options $DRY_RUN < /dev/null
done <<< "$REPOSITORIES"
