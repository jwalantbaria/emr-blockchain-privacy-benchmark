"""DPC-7 three-contract benchmark: plaintext, encrypted, encrypted+privacy.

WARNING: deploys fresh contracts and sends TRANSACTIONS to RPC. Use a NEW
Ganache workspace only; do not point at your working DPC-6 chain.

Modes:
 python scripts/benchmark.py --dry-run
 python scripts/benchmark.py --smoke --enable-transactions
 python scripts/benchmark.py --full --enable-transactions

S3 reuses the encrypted write and read batch of S2. It does not submit extra
transactions or perform 7 redundant RPC batches just because epsilon changes.
Only synthetic records are used unless --csv supplies a deliberately prepared,
properly de-identified merged dataset. Results are not clinical/production data.
"""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import math
import os
import platform
from pathlib import Path
import secrets
import sys
import time
import traceback
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from datasets import ALGORITHMS, SOLIDITY_NAMES, aggregate_query, deidentify_record, get_category_rows, load_merged_csv
from crypto_utils import create_key, decrypt_record, encrypt_record, from_json_bytes, noisy_count, to_json_bytes


CATEGORIES = ["personal", "treatment", "history"]
CASE_COLUMNS = [
    "run_id", "utc_timestamp", "chain_id", "genesis_hash", "contract", "category",
    "scenario", "algorithm", "records", "epsilon", "trial", "source_case", "source_contract_address",
    "contract_address", "deployment_gas", "deployment_ms", "gas_insert_total", "gas_insert_mean",
    "calldata_total_bytes", "original_total_bytes", "stored_total_bytes", "ciphertext_expansion_pct",
    "prepare_total_ms", "encryption_total_ms", "insert_rpc_receipt_total_ms", "fetch_rpc_total_ms",
    "decryption_total_ms", "anon_total_ms", "dp_total_ms", "json_display_total_ms",
    "anon_json_display_ms", "dp_json_display_ms", "total_insert_e2e_ms",
    "total_retrieve_display_ms", "total_anon_retrieve_display_ms", "total_dp_retrieve_display_ms",
    "insert_records_per_sec", "fetch_records_per_sec", "insert_successes", "fetch_successes",
    "verification_passed", "python_cpu_ms", "python_rss_mb_end", "privacy_query", "privacy_sensitivity",
    "privacy_true_count", "privacy_noisy_count", "privacy_noise", "privacy_abs_error", "privacy_sq_error",
    "privacy_relative_error_pct", "privacy_theoretical_variance", "notes"
]
RECORD_COLUMNS = [
    "run_id", "contract", "category", "scenario", "records", "trial", "record_index",
    "record_id_fragment", "plain_bytes", "stored_bytes", "prepare_ms", "encrypt_ms",
    "insert_rpc_receipt_ms", "insert_gas", "calldata_bytes", "fetch_rpc_ms",
    "decrypt_ms", "verify_ok", "tx_hash"
]

def ms(ns: int) -> float:
    return round(ns / 1e6, 6)


def tick() -> int:
    return time.perf_counter_ns()


def human_float(x, digits=6):
    return None if x is None else round(float(x), digits)


def mean(values):
    return sum(values) / len(values) if values else 0.0


def new_csv_writer(file_path: Path, fieldnames):
    f = file_path.open("w", encoding="utf-8", newline="")
    writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    f.flush()
    return f, writer


def make_config(mode, settings):
    if mode == "smoke":
        return [2], [1.0], 1
    return settings["dataset_sizes"], settings["epsilons"], settings["trials"]


def case_count(sizes, eps, trials):
    return len(CATEGORIES) * len(sizes) * trials * (2 + len(eps))


def workloads(sizes, eps, trials):
    writes = 2 * len(CATEGORIES) * trials * sum(sizes)
    return {"experiment_cases": case_count(sizes, eps, trials),
            "deployments": 2 * len(CATEGORIES) * len(sizes) * trials,
            "onchain_insertions": writes,
            "onchain_fetches": writes,
            "dp_evaluations": len(CATEGORIES) * len(sizes) * trials * len(eps),
            "epsilon_sum_per_dataset_if_all_published": round(sum(eps), 6),
            "epsilon_sum_per_dataset_if_all_trials_published": round(sum(eps) * trials, 6)}


def check_artifacts() -> dict:
    out = {}
    for category, contract_name in SOLIDITY_NAMES.items():
        path = ROOT / "build" / f"{contract_name}.json"
        if not path.exists():
            raise FileNotFoundError(f"Missing {path}; run: python scripts/compile_contracts.py")
        out[category] = json.loads(path.read_text(encoding="utf-8"))
    return out


def proc_rss_mb():
    try:
        import psutil
        return round(psutil.Process().memory_info().rss / (1024**2), 4)
    except ImportError:
        return None


def deploy(w3, acct, artifact, gaslimit, timeout):
    contract = w3.eth.contract(abi=artifact["abi"], bytecode=artifact["bytecode"])
    start = tick()
    tx_hash = contract.constructor().transact({"from": acct, "gas": gaslimit})
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=timeout)
    duration_ms = ms(tick()-start)
    if receipt["status"] != 1:
        raise RuntimeError("Contract deployment failed")
    deployed = w3.eth.contract(address=receipt.contractAddress, abi=artifact["abi"])
    return deployed, int(receipt.gasUsed), duration_ms


def one_case(w3, account, artifact, category, scenario, size, trial, dataset_seed, user_rows,
             gaslimit, timeout, run_id, chain_id, genesis, record_writer, record_file, samples):
    """One contract deployment + one batch insert + one batch fetch."""
    record_count = size
    base = {"run_id": run_id, "utc_timestamp": datetime.now(timezone.utc).isoformat(),
            "chain_id": chain_id, "genesis_hash": genesis,
            "contract": SOLIDITY_NAMES[category], "category": category,
            "scenario": scenario, "algorithm": ("NONE" if scenario == "S1_PLAINTEXT" else ALGORITHMS[category]),
            "records": size, "epsilon": "", "trial": trial, "source_case": "", "source_contract_address": ""}
    inputs = get_category_rows(category, size, dataset_seed, user_rows)
    keys = None if scenario == "S1_PLAINTEXT" else create_key(category)
    run_tag = uuid.uuid4().hex
    starting_cpu = time.process_time()
    deployed, deployment_gas, deployment_ms = deploy(w3, account, artifact, gaslimit, timeout)
    line_metrics = []
    retrieved_records = []
    rows_for_display = []
    all_plain, all_stored, all_calldata = 0, 0, 0
    p_ms, e_ms, i_ms, f_ms, d_ms, gas_sum = 0.0, 0.0, 0.0, 0.0, 0.0, 0
    insert_successes = fetch_successes = 0
    for j, data in enumerate(inputs):
        p0 = tick()
        plain = to_json_bytes(data)
        prepare_ms = ms(tick()-p0)
        e0 = tick()
        stored = plain if keys is None else encrypt_record(category, plain, keys)
        encrypt_ms = 0.0 if keys is None else ms(tick()-e0)
        # Randomized opaque record IDs prevent collisions across runs; no source IDs
        # are written into the contract's publicly indexed recordID/patientRef fields.
        ref = hashlib.sha256(f"{run_tag}|patient|{j}".encode()).digest()
        rid = hashlib.sha256(f"{run_tag}|record|{j}".encode()).digest()
        tx0 = tick()
        tx_hash = deployed.functions.addRecord(rid, ref, stored).transact({"from": account, "gas": gaslimit})
        receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=timeout)
        insert_ms = ms(tick()-tx0)
        if int(receipt.status) != 1:
            raise RuntimeError(f"Record insertion failed: {category} {scenario} record {j}")
        insert_successes += 1
        transaction = w3.eth.get_transaction(tx_hash)
        calldata_bytes = len(transaction["input"])
        fetch0 = tick()
        fetched = bytes(deployed.functions.getRecord(rid).call({"from": account}))
        fetch_ms = ms(tick()-fetch0)
        if stored != fetched:
            raise AssertionError(f"Stored/read bytes differ: {category} {scenario} {j}")
        dec0 = tick()
        recovered = fetched if keys is None else decrypt_record(category, fetched, keys)
        decrypt_ms = 0.0 if keys is None else ms(tick()-dec0)
        if recovered != plain:
            raise AssertionError(f"Decrypt mismatch: {category} {scenario} {j}")
        roundtrip = from_json_bytes(recovered)
        if roundtrip != data:
            raise AssertionError(f"Original JSON mismatch: {category} {scenario} {j}")
        fetch_successes += 1
        retrieved_records.append(roundtrip)
        if j < 250:
            rows_for_display.append(roundtrip)
        gas = int(receipt.gasUsed)
        record_line = {"run_id": run_id, "contract": SOLIDITY_NAMES[category], "category": category,
                       "scenario": scenario, "records": size, "trial": trial, "record_index": j,
                       "record_id_fragment": rid.hex()[:12], "plain_bytes": len(plain), "stored_bytes": len(stored),
                       "prepare_ms": prepare_ms, "encrypt_ms": encrypt_ms,
                       "insert_rpc_receipt_ms": insert_ms, "insert_gas": gas,
                       "calldata_bytes": calldata_bytes, "fetch_rpc_ms": fetch_ms,
                       "decrypt_ms": decrypt_ms, "verify_ok": True, "tx_hash": tx_hash.hex()}
        record_writer.writerow(record_line)
        record_file.flush()  # preserve results if interrupted; slight I/O overhead outside timed spans
        line_metrics.append(record_line)
        all_plain += len(plain); all_stored += len(stored); all_calldata += calldata_bytes
        p_ms += prepare_ms; e_ms += encrypt_ms; i_ms += insert_ms; f_ms += fetch_ms; d_ms += decrypt_ms
        gas_sum += gas
    if int(deployed.functions.getRecordCount().call()) != record_count:
        raise AssertionError("On-chain count mismatch")
    display0 = tick()
    display_json = json.dumps(retrieved_records, ensure_ascii=False, sort_keys=True)
    display_ms = ms(tick()-display0)
    # Display here is Python JSON formatting; actual browser DOM timings use display_benchmark.html.
    # Display samples ONLY for synthetic mode; never export user CSV patient-level values.
    if user_rows is None and trial == 1:
        samples.append({"category": category, "scenario": scenario, "records": size,
                        "items": rows_for_display})
    encryption_insert_e2e_ms = p_ms + e_ms + i_ms
    total_fetch_e2e_ms = f_ms + d_ms + display_ms
    cpu_ms = round((time.process_time()-starting_cpu) * 1000, 6)
    summary = dict(base)
    summary.update({
        "contract_address": deployed.address, "deployment_gas": deployment_gas, "deployment_ms": deployment_ms,
        "gas_insert_total": gas_sum, "gas_insert_mean": round(gas_sum / size, 4),
        "calldata_total_bytes": all_calldata, "original_total_bytes": all_plain,
        "stored_total_bytes": all_stored, "ciphertext_expansion_pct": human_float((all_stored / all_plain - 1)*100),
        "prepare_total_ms": human_float(p_ms), "encryption_total_ms": human_float(e_ms),
        "insert_rpc_receipt_total_ms": human_float(i_ms), "fetch_rpc_total_ms": human_float(f_ms),
        "decryption_total_ms": human_float(d_ms), "anon_total_ms": 0, "dp_total_ms": 0,
        "json_display_total_ms": display_ms, "anon_json_display_ms": "", "dp_json_display_ms": "",
        "total_insert_e2e_ms": human_float(encryption_insert_e2e_ms),
        "total_retrieve_display_ms": human_float(total_fetch_e2e_ms),
        "total_anon_retrieve_display_ms": "", "total_dp_retrieve_display_ms": "",
        "insert_records_per_sec": human_float(size/(encryption_insert_e2e_ms/1000)),
        "fetch_records_per_sec": human_float(size/(total_fetch_e2e_ms/1000)),
        "insert_successes": insert_successes, "fetch_successes": fetch_successes,
        "verification_passed": True, "python_cpu_ms": cpu_ms, "python_rss_mb_end": proc_rss_mb(),
        "notes": "fresh deployment; insert + eth_call fetch measured; JSON formatting is not browser DOM rendering",
    })
    return summary, retrieved_records


def privacy_cases(category, size, trial, epsilons, encrypted_case, decoded_rows, run_id, samples):
    anon0 = tick()
    deidentified = [deidentify_record(category, row) for row in decoded_rows]
    anon_ms = ms(tick()-anon0)
    display0 = tick()
    anon_str = json.dumps(deidentified, ensure_ascii=False, sort_keys=True)
    anon_display_ms = ms(tick()-display0)
    query_name, exact_count, sensitivity = aggregate_query(category, decoded_rows)
    outputs = []
    # No additional blockchain transaction and no repeated fetch/decrypt for every epsilon.
    for epsilon in epsilons:
        dp0 = tick()
        noisy, noise = noisy_count(exact_count, epsilon, sensitivity)
        dp_ms = ms(tick()-dp0)
        dp_res = {"query": query_name, "epsilon": epsilon, "value": noisy, "true_count": exact_count}
        dp_render0 = tick()
        _ = json.dumps(dp_res, separators=(",", ":"))
        dp_render_ms = ms(tick()-dp_render0)
        c = dict(encrypted_case)
        c.update({
            "utc_timestamp": datetime.now(timezone.utc).isoformat(), "scenario": "S3_ENCRYPTED_PRIVACY",
            "epsilon": epsilon, "source_case": "S2_ENCRYPTED", "source_contract_address": encrypted_case["contract_address"],
            "anon_total_ms": anon_ms, "dp_total_ms": dp_ms,
            "anon_json_display_ms": anon_display_ms, "dp_json_display_ms": dp_render_ms,
            "total_anon_retrieve_display_ms": human_float(float(encrypted_case["fetch_rpc_total_ms"]) + float(encrypted_case["decryption_total_ms"]) + anon_ms + anon_display_ms),
            "total_dp_retrieve_display_ms": human_float(float(encrypted_case["fetch_rpc_total_ms"]) + float(encrypted_case["decryption_total_ms"]) + dp_ms + dp_render_ms),
            "privacy_query": query_name, "privacy_sensitivity": sensitivity, "privacy_true_count": exact_count,
            "privacy_noisy_count": human_float(noisy), "privacy_noise": human_float(noise),
            "privacy_abs_error": human_float(abs(noise)), "privacy_sq_error": human_float(noise ** 2),
            "privacy_relative_error_pct": human_float(abs(noise) / exact_count * 100) if exact_count > 0 else "",
            "privacy_theoretical_variance": human_float(2 * (sensitivity/epsilon) ** 2),
            "notes": "SHARED S2 chain write/read/decrypt; no added transaction; anonymization and DP are separate outputs; prototype Laplace, not audited production DP",
        })
        outputs.append(c)
    if trial == 1 and size in (10, 100, 250) and decoded_rows and len(samples) < 1000:
        # Samples are generated from synthetic input only; export gating occurs in main.
        samples.append({"category": category, "scenario": "S3_DEIDENTIFIED", "records": size,
                        "items": deidentified[:250]})
    return outputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="print workload; do not connect or write")
    mode.add_argument("--smoke", action="store_true", help="2 synthetic records, 1 epsilon, 1 trial")
    mode.add_argument("--full", action="store_true", help="10/100/250 records, 7 epsilons, 5 trials")
    parser.add_argument("--enable-transactions", action="store_true", help="acknowledge fresh-contract deployment and writes")
    parser.add_argument("--csv", default=None, help="optional joined 26-field synthetic/de-identified CSV, one person per row")
    parser.add_argument("--output", default=None, help="output directory; defaults to results/UTC timestamp")
    parser.add_argument("--rpc", default=None, help="RPC override, only use a new Ganache workspace")
    parser.add_argument("--yes-new-workspace", action="store_true", help="skip interactive confirmation after you personally verify new workspace")
    args = parser.parse_args()
    settings = json.loads((ROOT / "settings.json").read_text(encoding="utf-8"))
    sizes, epsilons, trials = make_config("smoke" if args.smoke else "full", settings)
    sizing = workloads(sizes, epsilons, trials)
    print("CONFIG:", json.dumps({"sizes": sizes, "epsilons": epsilons, "trials": trials, **sizing}, indent=2))
    print("WARNING: Use synthetic/de-identified records only. Public RPC can read all on-chain bytes.")
    print("All seven epsilon values over the SAME real dataset would compose (basic):", sizing["epsilon_sum_per_dataset_if_all_published"])
    if args.dry_run:
        return
    if not args.enable_transactions:
        parser.error("You must add --enable-transactions to deploy and insert records")
    if args.csv and args.smoke:
        parser.error("Smoke test always uses synthetic records; omit --csv")
    user_rows = load_merged_csv(args.csv) if args.csv else None
    artifacts = check_artifacts()
    try:
        from web3 import Web3
    except ImportError as e:
        raise SystemExit("Install dependencies first: python -m pip install -r requirements.txt") from e
    rpc = args.rpc or settings["rpc_url"]
    w3 = Web3(Web3.HTTPProvider(rpc, request_kwargs={"timeout": settings["receipt_timeout_seconds"]}))
    if not w3.is_connected():
        raise SystemExit(f"Cannot connect to Ganache RPC {rpc}. Check new workspace is running.")
    chain_id = int(w3.eth.chain_id)
    genesis = w3.eth.get_block(0)["hash"].hex()
    block = int(w3.eth.block_number)
    accounts = w3.eth.accounts
    if not accounts:
        raise SystemExit("No Ganache unlocked accounts. Use Ganache desktop RPC with accounts available.")
    index = settings["account_index"]
    if index >= len(accounts):
        raise SystemExit("Ganache account_index is out of range")
    account = accounts[index]
    print("\nCHAIN VERIFICATION (do not use your original DPC-6 workspace):")
    print(f"RPC: {rpc} | chainId: {chain_id} | genesis: {genesis} | latest block: {block}")
    print(f"Transaction sender (public address only): {account}")
    if not args.yes_new_workspace:
        if input("Type NEW GANACHE WORKSPACE to deploy fresh benchmark contracts: ").strip() != "NEW GANACHE WORKSPACE":
            raise SystemExit("Aborted; no transactions sent.")
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_id = f"{timestamp}_{secrets.token_hex(4)}"
    out = Path(args.output) if args.output else (ROOT / "results" / run_id)
    out.mkdir(parents=True, exist_ok=False)
    (out / "manifest.json").write_text(json.dumps({
        "run_id": run_id, "run_utc": datetime.now(timezone.utc).isoformat(),
        "host": {"operating_system": platform.platform(), "python": platform.python_version(),
                 "processor": platform.processor()},
        "mode": "smoke" if args.smoke else "full", "dataset": "user deidentified CSV" if user_rows else "synthetic",
        "config": {"sizes": sizes, "epsilons": epsilons, "trials": trials, "seed": settings["dataset_seed"]},
        "workload": sizing, "chain": {"rpc_url": rpc, "chain_id": chain_id, "genesis_hash": genesis,
                 "initial_block_number": block, "public_sender": account},
        "artifacts": {k: {"solc": v["solc"], "sourceSha256": v["sourceSha256"], "evmVersion": v["evmVersion"]} for k,v in artifacts.items()},
        "notes": "Only for a controlled local Ganache study. No clinical security or public-chain validation.",
    }, indent=2), encoding="utf-8")
    case_file, case_writer = new_csv_writer(out / "case_summary.csv", CASE_COLUMNS)
    record_file, record_writer = new_csv_writer(out / "per_record.csv", RECORD_COLUMNS)
    samples = []
    try:
        for category in CATEGORIES:
            for size in sizes:
                for trial in range(1, trials+1):
                    baseline = {}
                    for scenario in (("S1_PLAINTEXT", "S2_ENCRYPTED") if trial % 2 else ("S2_ENCRYPTED", "S1_PLAINTEXT")):
                        print(f"{category:9s} n={size:3d} trial={trial} {scenario} ...", flush=True)
                        result, decoded = one_case(
                            w3, account, artifacts[category], category, scenario, size, trial,
                            settings["dataset_seed"], user_rows,
                            settings["transaction_gas_limit"], settings["receipt_timeout_seconds"],
                            run_id, chain_id, genesis, record_writer, record_file, samples)
                        case_writer.writerow(result); case_file.flush()
                        baseline[scenario] = (result, decoded)
                    s2_result, s2_decoded = baseline["S2_ENCRYPTED"]
                    new_cases = privacy_cases(category, size, trial, epsilons, s2_result, s2_decoded, run_id,
                                              samples if user_rows is None else [])
                    for r in new_cases:
                        case_writer.writerow(r); case_file.flush()
                    print(f"  privacy evaluated for {len(new_cases)} epsilons (shared S2 blockchain records)", flush=True)
    except Exception:
        (out / "ERROR.txt").write_text(traceback.format_exc(), encoding="utf-8")
        print("ERROR; partial CSVs preserved at:", out, file=sys.stderr)
        raise
    finally:
        case_file.close(); record_file.close()
    if user_rows is None:
        (out / "display_samples.json").write_text(json.dumps(samples, indent=2, ensure_ascii=False), encoding="utf-8")
    print("\nCOMPLETE. Raw results:", out)
    print("Generate summary and charts: python scripts/analyze.py --input", out)
    print("Optional DOM rendering: open display_benchmark.html and select display_samples.json")


if __name__ == "__main__":
    main()
