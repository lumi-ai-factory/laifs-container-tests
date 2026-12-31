# LUMI AI Factory Container Tests

**Performance benchmarks for LUMI AI Factory container images.**

This repository provides a set of tests for benchmarking container images built using the
[LUMI AI Factory container recipes](https://github.com/lumi-ai-factory/laifs-container-recipes).
The included tests are intended to ensure that the container images perform well for running
typical deep learning workloads. The `unframe` directory has the test files for the
[Unframe test runner](https://github.com/lumi-ai-factory/unframe) (WIP), `benchmarks` the
benchmark files that the tests run, and `scripts` the scripts for preparing data, running tests
and reporting their results.

## Benchmarks

The tests of each library, and the sources and licenses of the benchmark files obtained from
external sources:

| Library | Tests | Source | License |
|---|---|---|---|
| Accelerate | `accelerate-*` | [huggingface/accelerate](https://github.com/huggingface/accelerate) | [Apache 2.0](https://github.com/huggingface/accelerate/blob/main/LICENSE) |
| BitsAndBytes | `bitsandbytes-*` | [bitsandbytes-foundation/bitsandbytes](https://github.com/bitsandbytes-foundation/bitsandbytes) | [MIT](https://github.com/bitsandbytes-foundation/bitsandbytes/blob/main/LICENSE) |
| MPI | `osu-*` | – | – |
| PEFT | `peft-*` | [huggingface/peft](https://github.com/huggingface/peft) | [Apache 2.0](https://github.com/huggingface/peft/blob/main/LICENSE) |
| PyTorch | `pytorch-*` | [Lumi-supercomputer/LUMI-AI-Guide](https://github.com/Lumi-supercomputer/LUMI-AI-Guide) | [CC BY 4.0](https://github.com/Lumi-supercomputer/LUMI-AI-Guide/blob/main/LICENSE) |
| RCCL | `rccl-*` | – | – |
| Transformers | `transformers-*` | [huggingface/transformers](https://github.com/huggingface/transformers) | [Apache 2.0](https://github.com/huggingface/transformers/blob/main/LICENSE) |
| vLLM | `vllm-*` | – | – |

Each benchmark directory has an `ext.json` file with permalinks to the files obtained from
external sources, and an `ext.diff` file with the local changes to them. To update the diff
files after changing those files:

```bash
python3 scripts/get_diffs.py
```

## Usage

The tests run on LUMI. The scripts read local settings from a `.env` file at the top of the
repository, which git ignores: the LUMI project for the Slurm allocations and, if needed, a
Hugging Face token for gated repositories and higher download rate limits. For example:

```bash
export SBATCH_ACCOUNT=<your-project-id>
export HF_TOKEN=<your-hugging-face-token>
```

Keep the file private if it contains a token: `chmod 600 .env`.

### Preparing data

The tests download the models and datasets that they need when they first use them, into the
`data` directory at the top of the repository. To prepare all of them beforehand, for example on
a login node:

```bash
scripts/prepare_data.sh /appl/local/laifs/containers/lumi-multitorch-latest.sif
```

This downloads about 710 GB, 470 GB of which is the model of the multi-node vLLM test, which
isn't in the default set of tests. To prepare only some items, list them after the image:
`imagenet`, `torchvision` or any of the Hugging Face repositories in the script. With
`--dry-run`, the script only shows what it would do.

The PyTorch tests use the [Tiny ImageNet](https://www.kaggle.com/c/tiny-imagenet) dataset in
HDF5 format, which the scripts copy into `benchmarks/pytorch` on LUMI. On other systems, convert
it yourself by following the
[LUMI AI guide](https://github.com/Lumi-supercomputer/LUMI-AI-Guide/tree/f38ac0ba6c6e16bda19ca468e96d00bb61226245/03-file-formats#hdf5),
and see the [ImageNet terms of access](https://www.image-net.org/download.php).

### Running tests

Tests are run using the Unframe test runner, from test files that specify Slurm parameters,
commands to run, and functions to parse and validate the results. The `scripts/run_tests.sh`
script installs the dependencies and runs a set of tests in parallel Slurm allocations. To test
the latest released container image:

```bash
scripts/run_tests.sh /appl/local/laifs/containers/lumi-multitorch-latest.sif
```

The arguments are `[<project>] <SIF file> [<release name> [<tag>]]`:

- `<project>`: the LUMI project for the Slurm allocations, if it isn't in `SBATCH_ACCOUNT`.
- `<SIF file>`: the container image to test.
- `<release name>`: the name of the output directory and report, by default the name of the
  image file behind any symbolic link. An empty name (`""`) keeps the default. The caches of
  compiled kernels in `data/cache` are always named after the image file.
- `<tag>`: the Unframe tag of the tests to run, by default `release`. The tags are at the top of
  each test file.

Two environment variables change the allocations:

- `SLURM_PARTITION`: the partition, by default `standard-g`. With `dev-g`, the time limit of
  each allocation is 1 hour instead of 2.
- `NUM_SINGLE_NODE_GROUPS`: the number of one-node allocations, by default 3.

For instance, to run the vLLM tests, including the multi-node test, which isn't in `release`:

```bash
scripts/run_tests.sh /appl/local/laifs/containers/lumi-multitorch-latest.sif "" vllm
```

### Inspecting results

The test report, with the results of each test and the nodes that it ran on, is printed to your
terminal. Each run of `scripts/run_tests.sh` keeps its output in its own directory,
`out/<release name>/<start time>/`:

- `<release name>-tests.md`: the test report
- `reports/`: the report of each Slurm allocation
- `stdio/`: the standard output and error streams of the tests
- `perflogs/`: the parsed results and validation status of each test as CSV

To collect the results of a test from all runs into one CSV file:

```bash
awk 'FNR > 1 || NR == 1' out/<release name>/*/perflogs/*/<test name>.csv
```

## Contributing

We welcome contributions! Please open an
[issue](https://github.com/lumi-ai-factory/laifs-container-tests/issues) or submit a pull request.

## License

This project is licensed under the [MIT License](LICENSE). For the licensing information of
external sources used in the project, please see the [Benchmarks section](#benchmarks).
