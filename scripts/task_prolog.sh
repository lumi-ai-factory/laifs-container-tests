#!/bin/bash
#
# srun task prolog, set by run_tests.sh. Runs on the host before each task,
# with the task's environment.

# The nodes of each job step, for make_report.py. Slurm prints a "print <text>"
# line in the task's output.
if [[ $SLURM_PROCID == 0 ]]; then
    echo "print Nodes: $SLURM_STEP_NODELIST"
fi

# A MIOpen user database for each task, as MIOpen 3.5 (ROCm 7.14) crashes when
# ranks on a node create or write the same one at the same time. Slurm sets a
# variable in the task from an "export <name>=<value>" line.
if [[ -n $MIOPEN_USER_DB_PATH ]]; then
    MIOPEN_USER_DB_PATH=$MIOPEN_USER_DB_PATH/task-$SLURM_LOCALID
    mkdir -p "$MIOPEN_USER_DB_PATH"
    echo "export MIOPEN_USER_DB_PATH=$MIOPEN_USER_DB_PATH"
fi
