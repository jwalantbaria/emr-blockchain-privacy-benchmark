# Blockchain-based encrypted EMR benchmark (Paper 1)

Source-code release candidate for **Performance Evaluation of Blockchain-Based Encrypted Electronic Medical Records with Live Laplace-Perturbed Aggregate Queries** by Jwalant Babubhai Baria and Dr. Safvan Vahora. Correspondence: jwalant.baria@gmail.com.

**Research prototype only.** This is not a deployable healthcare system. No real patient data, fitted patient-level statistics, encryption keys, blockchain state, contracts deployed in the original workspace, original input fingerprints, or experiment outputs are supplied. The actual benchmark/analysis source is retained; the originally machine-specific drivers were adapted only for independently prepared local datasets and the new execution workspace. See SOURCE_PROVENANCE.tsv. The actual experimental data and resource measurements are not reproduced by a synthetic smoke run.

## Environment
- Windows 11, Python 3.12.3; install the pinned direct dependencies from requirements.txt into a new virtual environment.
- Original experiments: Ganache Desktop 2.7.1, local RPC only (127.0.0.1:7546), chain ID 1337, Solidity 0.8.20, optimizer disabled, EVM Paris. Precompiled contract ABI/bytecode supplied; recompile with scripts/compile_contracts.py if needed (compiler download).
- S2 retained trial keys use Windows current-user DPAPI; never share its directory. There is no key management protocol or RBAC, no cumulative DP enforcement, and no implementation-level DP assurance.

## Start with synthetic data
Use PowerShell from the repository root:
```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$py = (Resolve-Path .\.venv\Scripts\python.exe).Path
$env:EMR_PRIVATE_ROOT = Join-Path $env:LOCALAPPDATA 'EMR_Paper1_Reproduction'
$env:EMR_DATA_DIR = Join-Path $env:EMR_PRIVATE_ROOT 'inputs'
$env:EMR_RUN_PLAN = Join-Path $env:EMR_PRIVATE_ROOT 'LOCAL_RUN_PLAN.json'
& $py -B scripts/self_test.py
& $py -B scripts/generate_synthetic_inputs.py --output $env:EMR_DATA_DIR
```
Create a **fresh** Ganache Desktop workspace with HTTP RPC bound to 127.0.0.1, port 7546, chain ID 1337, sufficient test account balance and block gas limit. Do not connect to an existing chain with patient data. Select a new workspace. Use the original settings.json for the full workload. Generate a private run plan (does not change chain state):
```powershell
& $py -B scripts/prepare_local_plan.py --data-dir $env:EMR_DATA_DIR --output $env:EMR_RUN_PLAN --kind synthetic
& $py -B scripts/run_phase4_matched.py
```
Default driver invocation is read-only preflight. For a small independent trial, use scripts/run_csv_case.py and scripts/run_live_privacy.py; the smoke script checks all four scenarios using a fresh in-memory chain (Node.js plus installed Ganache npm module 7.9.1). The smoke engine version differs from the original Desktop version; use the original Desktop version for comparable full measurements. Run it with:
```powershell
& $py -B scripts/smoke_test.py --ganache-module 'C:\path\to\node_modules\ganache' --workdir (Join-Path $env:LOCALAPPDATA 'EMR_Reproduction_Smoke_New')
```
Use a new test path each time. The smoke test uses fresh fictional inputs and a separate temporary chain, not the existing research chain. It is not a security audit.

## Full experiment
Only run on authorized, isolated local infrastructure. Never insert credentials or identifiable records. S1 writes plaintext, which anyone with chain access could read. Restricted eICU data must never be posted or shared through this repository. Code does not automatically grant dataset authorization, ethics clearance or institutional approval.

The eICU Collaborative Research Database v2.0 is credentialed: https://doi.org/10.13026/C2WM1R. Access and usage restrictions: https://physionet.org/content/eicu-crd/view-dua/2.0/. Researchers must independently obtain the dataset and prepare the nine category CSVs. See DATA_PREPARATION.md; the private original CSVs are not distributed. Use the same local CSVs throughout each run; plan generation pins their local checksums and new-chain genesis. For credentialed data select --kind credentialed only after the necessary approvals; keep private root and inputs outside the repository.

Workload: 10/100/250 rows per category, five independent trials, seven epsilon values 0.05, 0.1, 0.4, 0.5, 0.7, 1, 2. S1 and S2 each have 45 cases; S3 has 315 fresh read-only runs of matched S2 ciphertext. S4 is a separate personal-details-only exploratory extension, 105 read-only cases. Pauses: 100 ms after each individual insert/fetch, excluded from active timings but included in sustained throughput. Total 510 cases, 10,800 writes and 61,200 verified row reads. A full fresh run is long. Do not use the results of synthetic runs as reported paper values.
```powershell
& $py -B scripts/run_phase4_matched.py --execute
& $py -B scripts/analyze_phase5_aes.py --input (Join-Path $env:EMR_PRIVATE_ROOT 'AES192_MATCHED_01') --output (Join-Path $env:EMR_PRIVATE_ROOT 'PHASE5_AES192_RESULTS')
& $py -B scripts/run_s4_matched.py
& $py -B scripts/run_s4_matched.py --execute
& $py -B scripts/compile_complete_aes_results.py --private-root $env:EMR_PRIVATE_ROOT --out (Join-Path $env:EMR_PRIVATE_ROOT 'COMPLETE_AES192_RESULTS')
& $py -B scripts/prepare_publication_metrics.py (Join-Path $env:EMR_PRIVATE_ROOT 'COMPLETE_AES192_RESULTS') (Join-Path $env:EMR_PRIVATE_ROOT 'publication_analysis')
& $py -B scripts/build_jnca_figures.py --complete-results (Join-Path $env:EMR_PRIVATE_ROOT 'COMPLETE_AES192_RESULTS') --publication-metrics (Join-Path $env:EMR_PRIVATE_ROOT 'publication_analysis\publication_metrics.json') --output (Join-Path $env:EMR_PRIVATE_ROOT 'figures')
```
The complete analysis checks the original full workload, not a short smoke run. The supplied S4 resume driver is historical recovery code for an interrupted run and should not be used automatically. Full outputs are private by default, including true/noisy counts, per-record metrics, and paired exact/perturbed S4 workbooks. No output may be published without disclosure review. Timing and stochastic noise vary between runs; the supplied full-workload code is not a guarantee of identical numerical observations.

## Attribution and licensing
Solidity source retains its original SPDX identifier. All other source licensing and public release require coauthor/institutional approval; no additional license grant is asserted by this local candidate. Cite the paper when bibliographic details are available, and cite the original eICU database publication and dataset. See the local review checklist outside the repository before publication.
