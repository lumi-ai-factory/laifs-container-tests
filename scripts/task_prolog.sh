#!/bin/bash
#
# srun task prolog, set by run_tests.sh. Runs on the host before each task,
# with the task's environment.

# The nodes of each job step, for make_report.py. Slurm prints a "print <text>"
# line in the task's output.
if [[ $SLURM_PROCID == 0 ]]; then
    echo "print Nodes: $SLURM_STEP_NODELIST"
fi

# Create the node-local MIOpen cache directory before the ranks start, as
# MIOpen 3.5 (ROCm 7.14) can crash when they create it at the same time
if [[ -n $MIOPEN_USER_DB_PATH ]]; then
    mkdir -p "$MIOPEN_USER_DB_PATH"
fi
