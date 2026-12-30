# Environment for the containers: no $HOME, test data in data/, the MIOpen
# cache in node-local /tmp and other kernel caches kept for each image. Run
# from the repository root.
#
# Usage: source scripts/container_env.sh <cache name, such as the image name>

if [[ -z $1 ]]; then
    echo "Usage: source scripts/container_env.sh <cache name>" >&2
    return 1
fi

# Keep packages in ~/.local and other files in $HOME out of the tests
export SINGULARITY_NO_HOME=1

# Hugging Face models and torchvision's weights, shared between tests and runs
export HF_HOME=$PWD/data/huggingface
export TORCH_HOME=$PWD/data/torch

# MIOpen's SQLite cache times out on Lustre with many ranks. The user database
# of each task goes in a subdirectory, set by scripts/task_prolog.sh.
export MIOPEN_CUSTOM_CACHE_DIR=/tmp/$USER-miopen-cache/$1
export MIOPEN_USER_DB_PATH=$MIOPEN_CUSTOM_CACHE_DIR

# Compiled kernels and graphs, kept between runs. Without these, vLLM, Triton,
# comgr and tvm-ffi write to $HOME, and Inductor to /tmp.
CACHE_DIR=$PWD/data/cache/$1

export VLLM_CACHE_ROOT=$CACHE_DIR/vllm
export TRITON_CACHE_DIR=$CACHE_DIR/triton
export TORCHINDUCTOR_CACHE_DIR=$CACHE_DIR/torchinductor
export AMD_COMGR_CACHE_DIR=$CACHE_DIR/comgr
export TVM_FFI_CACHE_DIR=$CACHE_DIR/tvm-ffi

mkdir -p $VLLM_CACHE_ROOT $TRITON_CACHE_DIR $TORCHINDUCTOR_CACHE_DIR $AMD_COMGR_CACHE_DIR $TVM_FFI_CACHE_DIR
