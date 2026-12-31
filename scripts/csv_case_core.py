"""CSV-specific adaptation of the existing benchmark one_case; same storage contracts."""
import hashlib, json, time, uuid
from datetime import datetime, timezone
from benchmark import tick, ms, human_float, deploy, proc_rss_mb
from datasets import ALGORITHMS, SOLIDITY_NAMES
from crypto_utils import create_key, encrypt_record, decrypt_record, to_json_bytes, from_json_bytes

def one_case(w3, account, artifact, category, scenario, size, trial, rows,
             gaslimit, timeout, run_id, chain_id, genesis, record_writer, record_file, samples, pause_seconds, retained_keys=None):
    """One contract deployment + one batch insert + one batch fetch."""
    record_count = size
    base = {"run_id": run_id, "utc_timestamp": datetime.now(timezone.utc).isoformat(),
            "chain_id": chain_id, "genesis_hash": genesis,
            "contract": SOLIDITY_NAMES[category], "category": category,
            "scenario": scenario, "algorithm": ("NONE" if scenario == "S1_PLAINTEXT" else ALGORITHMS[category]),
            "records": size, "epsilon": "", "trial": trial, "source_case": "", "source_contract_address": ""}
    inputs = rows
    keys = None if scenario == "S1_PLAINTEXT" else create_key(category)
    if retained_keys is not None:
        if keys is None:raise ValueError("Cannot retain plaintext key")
        retained_keys.update(keys)
    run_tag = uuid.uuid4().hex
    starting_cpu = time.process_time()
    deployed, deployment_gas, deployment_ms = deploy(w3, account, artifact, gaslimit, timeout)
    line_metrics = []
    retrieved_records = []
    all_plain, all_stored, all_calldata = 0, 0, 0
    p_ms, e_ms, i_ms, f_ms, d_ms, gas_sum = 0.0, 0.0, 0.0, 0.0, 0.0, 0
    insert_successes = fetch_successes = 0
    pending=[]
    insert_phase_start=tick()
    for j, data in enumerate(inputs):
        p0 = tick()
        plain = to_json_bytes(data)
        prepare_ms = ms(tick()-p0)
        e0 = tick()
        stored = plain if keys is None else encrypt_record(category, plain, keys)
        encrypt_ms = 0.0 if keys is None else ms(tick()-e0)
        # Randomized opaque record IDs prevent collisions across runs; no source IDs
        # are written into the contract's publicly indexed recordID/patientRef fields.
        ref = hashlib.sha256(f"{run_tag}|patient|{data['patientunitstayid']}".encode()).digest()
        rid = hashlib.sha256(f"{run_tag}|record|{j}".encode()).digest()
        tx0 = tick()
        tx_hash = deployed.functions.addRecord(rid, ref, stored).transact({"from": account, "gas": gaslimit})
        receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=timeout)
        insert_ms = ms(tick()-tx0)
        if int(receipt.status) != 1:
            raise RuntimeError(f"Record insertion failed: {category} {scenario} record {j}")
        insert_successes += 1
        transaction = w3.eth.get_transaction(tx_hash)
        calldata = transaction["input"]
        calldata_bytes = len(bytes.fromhex(calldata[2:])) if isinstance(calldata, str) else len(calldata)
        pending.append((j,data,plain,stored,rid,tx_hash,receipt,prepare_ms,encrypt_ms,insert_ms,calldata_bytes))
        if (j+1)%10==0 or j+1==size:print(f"  {j+1}/{size} inserted",flush=True)
        if pause_seconds:time.sleep(pause_seconds)
    insert_phase_ms=ms(tick()-insert_phase_start)
    fetch_phase_start=tick()
    for j,data,plain,stored,rid,tx_hash,receipt,prepare_ms,encrypt_ms,insert_ms,calldata_bytes in pending:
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
        if samples is not None and j < 3:
            samples.append({"record_index": j, "original": data, "stored_payload": from_json_bytes(fetched), "decrypted": roundtrip, "tx_hash": tx_hash.hex(), "record_id": rid.hex()})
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
        print(f"  {j+1}/{size} verified", flush=True) if (j+1)%10==0 or j+1==size else None
        if pause_seconds: time.sleep(pause_seconds)
    if int(deployed.functions.getRecordCount().call()) != record_count:
        raise AssertionError("On-chain count mismatch")
    display0 = tick()
    display_json = json.dumps(retrieved_records, ensure_ascii=False, sort_keys=True)
    display_ms = ms(tick()-display0)
    fetch_phase_ms=ms(tick()-fetch_phase_start)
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
        "insert_phase_wall_ms":insert_phase_ms,"fetch_phase_wall_ms":fetch_phase_ms,
        "insert_sustained_records_per_sec":size*1000/insert_phase_ms,"fetch_sustained_records_per_sec":size*1000/fetch_phase_ms,
        "insert_rpc_mean_ms":i_ms/size,
        "insert_success_pct":100*insert_successes/size,"fetch_verification_pct":100*fetch_successes/size,
        "crypto_roundtrip_pct":100*fetch_successes/size if keys is not None else "",
        "encryption_mib_per_sec":all_plain/2**20/(e_ms/1000) if e_ms else "",
        "decryption_mib_per_sec":all_plain/2**20/(d_ms/1000) if d_ms else "",
        "notes": "final-v2; separate write/read phases; pause after EACH operation; fresh deployment; insert + eth_call fetch measured; sums of timed stages exclude configured pauses; JSON formatting is not browser DOM rendering",
    })
    return summary, retrieved_records

