// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

/**
 * RESEARCH BENCHMARK ONLY. DO NOT USE WITH REAL PATIENT DATA.
 * Each inherited store intentionally implements the same interface and storage
 * layout so category-specific input size and encryption effects can be compared.
 * Data submitted to a public blockchain (including this lab chain) is visible
 * to all peers. The store deliberately does NOT implement RBAC or encryption.
 * Encryption and privacy processing are measured off-chain by benchmark.py.
 */
abstract contract EMRBenchmarkStore {
    struct StoredRecord {
        bytes32 patientRef;
        bytes payload;
        uint256 insertedAt;
        bool exists;
    }

    mapping(bytes32 => StoredRecord) internal stored;
    bytes32[] internal recordIds;
    address public immutable benchmarkOwner;

    event RecordInserted(bytes32 indexed recordId, bytes32 indexed patientRef, uint256 payloadBytes);

    constructor() {
        benchmarkOwner = msg.sender;
    }

    function addRecord(bytes32 recordId, bytes32 patientRef, bytes calldata payload) external {
        require(msg.sender == benchmarkOwner, "benchmark owner only");
        require(!stored[recordId].exists, "duplicate record ID");
        require(payload.length > 0, "empty payload");
        stored[recordId] = StoredRecord({
            patientRef: patientRef,
            payload: payload,
            insertedAt: block.timestamp,
            exists: true
        });
        recordIds.push(recordId);
        emit RecordInserted(recordId, patientRef, payload.length);
    }

    function getRecord(bytes32 recordId) external view returns (bytes memory) {
        require(stored[recordId].exists, "record not found");
        return stored[recordId].payload;
    }

    function getRecordCount() external view returns (uint256) {
        return recordIds.length;
    }

    function getRecordIdAt(uint256 index) external view returns (bytes32) {
        return recordIds[index];
    }
}

contract PatientPersonalRecords is EMRBenchmarkStore {}
contract PatientTreatmentRecords is EMRBenchmarkStore {}
contract PatientPastHistoryRecords is EMRBenchmarkStore {}
