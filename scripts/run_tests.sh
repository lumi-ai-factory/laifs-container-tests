#!/bin/bash

# Exit if any command fails, including any command of a pipeline
set -eo pipefail

usage() {
    echo "Usage: $0 [<Slurm account>] <SIF file> [<release name> [<unframe tag>]]" >&2
    echo "Without a Slurm account, the project comes from SBATCH_ACCOUNT, for example in .env" >&2
    exit 1
}

# The Slurm project comes first, if given. A project is never an existing file
# or a name ending in .sif.
SLURM_ACCOUNT=
if [[ $# -ge 1 && ! -f $1 && $1 != *.sif ]]; then
    SLURM_ACCOUNT=$1
    shift
fi
[[ $# -ge 1 ]] || usage

# Resolve the image path before moving to the repository root, which other
# paths are relative to. Behind a symbolic link such as lumi-multitorch-latest.sif,
# use the current image file, so it stays the same during the run.
SIF_PATH=$(realpath "$1")
cd "$(dirname "$(realpath "$0")")/.."

# Local settings, such as the Slurm project in SBATCH_ACCOUNT
if [[ -f .env ]]; then
    source .env
fi
SLURM_ACCOUNT=${SLURM_ACCOUNT:-$SBATCH_ACCOUNT}
[[ -n $SLURM_ACCOUNT ]] || usage

UNFRAME_TAG=${3:-release}

if [[ ! -f $SIF_PATH ]]; then
    echo "$0: SIF file not found: $SIF_PATH" >&2
    exit 1
fi

# Without a release name, or with an empty one, the name of the image file
RELEASE_NAME=${2:-$(basename "$SIF_PATH" .sif)}

SLURM_PARTITION=${SLURM_PARTITION:-standard-g}

#
# Print test header
#

IMAGE_NAME=$(basename $SIF_PATH .sif)
SYSTEM_NAME=$(scontrol show config | awk '/ClusterName/ {print $3}')

GIT_URL="https://github.com/lumi-ai-factory/laifs-container-tests"
GIT_COMMIT=$(git describe --always --abbrev=7 --dirty=+ --exclude='*')

# Keep all output of this run in a directory named by its start time: the
# report, and unframe's stdio and perflogs
OUTPUT_DIR=out/$RELEASE_NAME/$(date -u +%Y-%m-%dT%H%M%SZ)
REPORT_DIR=$OUTPUT_DIR/reports
REPORT_FILE=$OUTPUT_DIR/$RELEASE_NAME-tests.md
mkdir -p $REPORT_DIR

cat << EOF | tee $REPORT_FILE
# Results of automated tests for $RELEASE_NAME

Image: $IMAGE_NAME<br>
System: $SYSTEM_NAME<br>
Test suite URL: $GIT_URL<br>
Test suite commit: $GIT_COMMIT

EOF

#
# Get ImageNet training data for LUMI AI guide PyTorch examples
#

scripts/prepare_data.sh $SIF_PATH imagenet

#
# Setup virtual environments
#

mkdir -p .virtualenvs

# Don't fill the pip cache in $HOME.
export PIP_NO_CACHE_DIR=1

# Unframe, and Python for the scripts that run outside the container
UNFRAME_VENV=.virtualenvs/unframe
if [ ! -d $UNFRAME_VENV ]; then
    python3.11 -m venv $UNFRAME_VENV
fi
# Install only when the requirements have changed since the last install
UNFRAME_INSTALLED=$UNFRAME_VENV/requirements.txt
if ! cmp -s requirements/unframe.txt $UNFRAME_INSTALLED; then
    $UNFRAME_VENV/bin/pip install \
        -U pip --force-reinstall -r requirements/unframe.txt 1>&2
    cp requirements/unframe.txt $UNFRAME_INSTALLED
fi

# Container
singularity run -B=$PWD $SIF_PATH bash -c "if [ ! -d .virtualenvs/$IMAGE_NAME ]; then \
    python3 -m venv .virtualenvs/$IMAGE_NAME --system-site-packages; \
    fi; \
    .virtualenvs/$IMAGE_NAME/bin/pip install -r requirements/container.txt 1>&2"

#
# Run tests
#

module purge && module load Local-LAIF lumi-aif-singularity-bindings

if [[ $SLURM_PARTITION == dev-g ]]; then
    JOB_TIMELIMIT=01:00:00
else
    JOB_TIMELIMIT=02:00:00
fi

# $HOME not mounted in the containers, and caches of compiled kernels named
# after the image file, the same as in prepare_data.sh and experiments/
source scripts/container_env.sh "$(basename "$SIF_PATH" .sif)"

# Put the nodes of each srun in the test's output, for the report, and give
# each task a MIOpen user database of its own
export SLURM_TASK_PROLOG=$PWD/scripts/task_prolog.sh

# Additional environment variables for GPU tests can be set here. For example, to limit the number of hardware queues used by the GPU
# export GPU_MAX_HW_QUEUES=2

# Single-node tests are split into groups that run in parallel, each in its
# own 1-node allocation. The groups take about as long as each other, by the
# durations of the tests in earlier runs in out/. Tests that need more nodes,
# or don't set --nodes, run in one 4-node allocation at the same time.
NUM_SINGLE_NODE_GROUPS=${NUM_SINGLE_NODE_GROUPS:-3}

list_tests() {
    $UNFRAME_VENV/bin/python3 scripts/list_tests.py unframe "$UNFRAME_TAG" "$@"
}
# The tests with the tag, in the order unframe runs them
TESTS=$(list_tests)
# "<single|multi> <name> [<name> ...]" for each allocation
TEST_GROUPS=$(list_tests $NUM_SINGLE_NODE_GROUPS out)

# Run the given tests in an allocation of <nodes> nodes, and write their report
# to <report file>. The report starts with the allocated nodes.
run_group() {
    local nodes=$1 report=$2
    shift 2
    local name_args=()
    for name in "$@"; do
        name_args+=(--name "$name")
    done

    salloc \
        --job-name=$JOB_NAME \
        --account=$SLURM_ACCOUNT \
        --partition=$SLURM_PARTITION \
        --exclusive \
        --nodes=$nodes \
        --time $JOB_TIMELIMIT \
        bash -c 'echo "Nodes: $SLURM_JOB_NODELIST"; exec "$@"' _ \
        $UNFRAME_VENV/bin/unframe \
        --dir unframe --tag $UNFRAME_TAG --prefix $OUTPUT_DIR --sysenv $SYSTEM_NAME --extra-args "{\"sif\": \"${SIF_PATH}\"}" \
        "${name_args[@]}" > $report
}

# Name the allocations of this run, so that they can be cancelled if the
# script is interrupted
JOB_NAME=laifs-container-tests-$$
# trap 'scancel --user=$USER --name=$JOB_NAME; exit 130' INT TERM HUP

PIDS=()
g=0
while read -r kind names; do
    [[ -z $kind ]] && continue
    if [[ $kind == multi ]]; then
        run_group 4 $REPORT_DIR/$RELEASE_NAME-multi-node.md $names &
    else
        # A background command expands its arguments in its own subshell, so
        # count the groups here
        run_group 1 $REPORT_DIR/$RELEASE_NAME-single-node-$g.md $names &
        g=$(( g + 1 ))
    fi
    PIDS+=($!)
done <<< "$TEST_GROUPS"

FAILED=0
for pid in "${PIDS[@]}"; do
    wait $pid || FAILED=1
done

# Append the summary and results to the report. With -p, tee still writes the
# file if stdout is gone, such as after a dropped SSH connection.
$UNFRAME_VENV/bin/python3 scripts/make_report.py $OUTPUT_DIR unframe $TESTS \
    | tee -p -a $REPORT_FILE

exit $FAILED
