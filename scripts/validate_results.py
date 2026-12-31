"""Validate a completed run's row counts and internal consistency.
Usage: python scripts/validate_results.py --input results/<run-directory>
"""
import argparse
import csv
import json
from collections import Counter
from pathlib import Path


def read_csv(path):
    with path.open(encoding="utf-8",newline="") as f:
        return list(csv.DictReader(f))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",type=Path,required=True)
    a=p.parse_args()
    manifest=json.loads((a.input/"manifest.json").read_text(encoding="utf-8"))
    summaries=read_csv(a.input/"case_summary.csv")
    records=read_csv(a.input/"per_record.csv")
    expected=manifest["workload"]
    errors=[]
    if len(summaries)!=expected["experiment_cases"]:
        errors.append(f"Cases: expected {expected['experiment_cases']}, found {len(summaries)}")
    if len(records)!=expected["onchain_insertions"]:
        errors.append(f"Record operations: expected {expected['onchain_insertions']}, found {len(records)}")
    counts=Counter(r["scenario"] for r in summaries)
    configs=manifest["config"]
    base=3*len(configs["sizes"])*configs["trials"]
    for scenario,required in [("S1_PLAINTEXT",base), ("S2_ENCRYPTED",base),
                               ("S3_ENCRYPTED_PRIVACY",base*len(configs["epsilons"]))]:
        if counts[scenario]!=required:
            errors.append(f"{scenario}: expected {required}, found {counts[scenario]}")
    bad_rows=[r for r in records if r["verify_ok"].lower()!="true"]
    if bad_rows:
        errors.append(f"Failed roundtrip verifications: {len(bad_rows)}")
    bad_cases=[r for r in summaries if r["verification_passed"].lower()!="true"]
    if bad_cases:
        errors.append(f"Failed case verifications: {len(bad_cases)}")
    for s3 in (r for r in summaries if r["scenario"]=="S3_ENCRYPTED_PRIVACY"):
        if s3["source_case"]!="S2_ENCRYPTED" or s3["contract_address"]!=s3["source_contract_address"]:
            errors.append("An S3 case does not show valid S2 contract reuse")
            break
    if errors:
        print("RESULTS VALIDATION FAILED:")
        for error in errors:print(" -",error)
        raise SystemExit(1)
    print("VALIDATED:",len(summaries),"cases,",len(records),"actual inserted-and-fetched records.")
    print("S3 gas/reads are the same S2 operations; no separate S3 on-chain measurements.")

if __name__=="__main__":main()
