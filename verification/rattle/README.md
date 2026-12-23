# CR-01 verification experiment

**Status — uncompiled proof draft.** The Windows workstation runs the Rust comparison and vector generator. Only a successful proof-enabled Rattle build and test run can establish that the AnTT obligations are discharged. Keep this directory outside the production review pipeline.

## Scope

For amounts in the same minor units and a rational limit num/den, the loan passes exactly when loan × den ≤ collateral × num. Equality passes. The [Rattle function](src/lib.rt) calls a comparison with the permitted exposure first. Its [specification](specs/Lib.antt) returns 0 for a strict excess and 1 otherwise. The [proof draft](proofs/Lib.antt) splits the comparison into two branches and delegates other obligations to the default tactic.

The caller must establish positive collateral and denominator, a threshold from zero to one inclusive and both products below 2^64. Invalid inputs are outside this theorem. The [Rust engine](../../engine/src/lib.rs) separately validates inputs and uses 128-bit products. This experiment cannot certify that implementation, extraction accuracy, currency matching, policy selection, human approval or the complete application.

## Reproduce the checks

From the deal-review root with the native dealer_engine extension installed, run the following.

```powershell
.venv\Scripts\python.exe -m pytest tests/test_rust_engine.py -ra
.venv\Scripts\python.exe verification/rattle/check.py
```

The checker compares 10 boundary cases and 10,000 seeded cases against exact Python fractions. It checks 32 committed Rattle tests against the native results. This validates the expected answers only. Use --write only to deliberately regenerate the vectors after reviewing differences.

## Linux proof run

Use an isolated x86-64 Linux host with AVX2. Follow [upstream prerequisites](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/README.md). Budget 32 GiB for bootstrapping. Install Bazelisk as bazel, Rust via rustup, gcc, Git and Bash. From a fresh deal-review checkout with Python 3.14 and uv, run the following.

```bash
set -eu
mkdir -p .cache
git clone --no-checkout https://github.com/anthropics/rattle.git .cache/rattle
git -C .cache/rattle checkout --detach 3237c1496bb7566637d2bacf51c67d8c984d4e56
(cd .cache/rattle/antt && rustup target add x86_64-unknown-linux-musl)
(cd .cache/rattle/rattle && ./bootstrap.sh)
uv venv --python 3.14 .cache/verification-env
uv pip install --python .cache/verification-env/bin/python ./engine
.cache/verification-env/bin/python verification/rattle/check.py --prove
```

The last command checks the pinned revision and runs Bazel's ltv_test target. To debug proof failures, run bazel build //:ltv from this directory and compare the generated goals with proofs/Lib.antt. Keep proofs enabled. Retain the toolchain revision, full proof output, reported assumptions and test log. Confirm the tests executed before recording a verified result. Never load customer PDFs or untrusted source into this research toolchain.

## Manual workflow

Run [Rattle CR-01](../../.github/workflows/rattle.yml) from a trusted commit on an isolated, disposable Linux x64 runner with the additional label `dealer-rattle`. Provide AVX2, at least 32 GiB RAM, sufficient disk for the toolchain, the tools listed above and uv. The job uses read-only repository access and saves the bootstrap and Bazel output as `rattle-log`. A queued or linted workflow supplies no proof evidence. Inspect the verdict, assumptions and executed test count before recording success.

The pinned source contains Windows-incompatible paths including `con.rs`. Check out the repository on a Linux filesystem. The Windows fetch alone cannot supply a working tree for the proof.

## Future candidates

After CR-01 builds, prioritize mandatory-rule aggregation and missing-evidence gates. Give each a separate contract with explicit review and failure states. Keep the model's natural-language interpretation outside these proofs.
