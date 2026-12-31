"""Compile all three benchmark stores with identical compiler options.
Run: python scripts/compile_contracts.py
Requires solc 0.8.20; py-solc-x downloads it on first use.
"""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTRACT_FILE = ROOT / "contracts" / "EMRBenchmarkStores.sol"
ARTIFACT_DIR = ROOT / "build"
NAMES = ["PatientPersonalRecords", "PatientTreatmentRecords", "PatientPastHistoryRecords"]


def main() -> None:
    from solcx import compile_standard, get_installed_solc_versions, install_solc
    version = "0.8.20"
    if not any(str(v) == version for v in get_installed_solc_versions()):
        print(f"Installing Solidity compiler {version} (requires internet)...")
        install_solc(version)
    source = CONTRACT_FILE.read_text(encoding="utf-8")
    input_json = {
        "language": "Solidity",
        "sources": {CONTRACT_FILE.name: {"content": source}},
        "settings": {
            "optimizer": {"enabled": False, "runs": 200},
            "evmVersion": "paris",  # no PUSH0, compatible with older Ganache EVMs
            "outputSelection": {"*": {"*": ["abi", "evm.bytecode.object"]}},
        },
    }
    compiled = compile_standard(input_json, solc_version=version)
    ARTIFACT_DIR.mkdir(exist_ok=True)
    for name in NAMES:
        output = compiled["contracts"][CONTRACT_FILE.name][name]
        artifact = {
            "contractName": name,
            "abi": output["abi"],
            "bytecode": "0x" + output["evm"]["bytecode"]["object"],
            "solc": version,
            "evmVersion": "paris",
            "optimizerEnabled": False,
            "sourceSha256": hashlib.sha256(source.encode()).hexdigest(),
        }
        (ARTIFACT_DIR / (name + ".json")).write_text(json.dumps(artifact, indent=2), encoding="utf-8")
        print("Compiled:", name)
    print("Contract artifacts:", ARTIFACT_DIR)


if __name__ == "__main__":
    main()
