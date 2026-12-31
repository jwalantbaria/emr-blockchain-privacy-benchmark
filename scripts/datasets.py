"""Generate only synthetic records with the same 16 + 7 + 3 field layout
as the user's DPC-6 categorized dataset. No real-patient data included.

The treatment and past-history payload fields omit a separate patient-unit-stay
link because the smart contract stores an opaque patientRef beside each payload.
The seven treatment and three past-history fields preserve the original names.
"""
import csv
import random
from pathlib import Path

PERSONAL_FIELDS = [
    "patientunitstayid", "patienthealthsystemstayid", "gender", "age",
    "ethnicity", "hospitalid", "wardid", "apacheadmissiondx",
    "admissionheight", "hospitaladmittime24", "hospitaldischargeyear",
    "hospitaldischargelocation", "hospitaldischargestatus",
    "admissionweight", "dischargeweight", "uniquepid"
]
TREATMENT_FIELDS = [
    "treatmentId", "treatmentString", "physicalExamId", "physicalExamPath",
    "physicalExamValue", "diagnosisId", "diagnosisString"
]
HISTORY_FIELDS = ["pasthistoryid", "pasthistorypath", "pasthistoryvaluetext"]
FIELDS = {
    "personal": PERSONAL_FIELDS,
    "treatment": TREATMENT_FIELDS,
    "history": HISTORY_FIELDS,
}
SOLIDITY_NAMES = {
    "personal": "PatientPersonalRecords",
    "treatment": "PatientTreatmentRecords",
    "history": "PatientPastHistoryRecords",
}
ALGORITHMS = {"personal": "AES-256-GCM", "treatment": "AES-192-GCM", "history": "AES-128-GCM"}


def synthetic_patient_row(index: int, seed: int) -> dict:
    r = random.Random(seed + index * 10007)
    age = r.randrange(18, 91)
    patient_id = f"SYN{index:07d}"
    return {
        "patientunitstayid": str(1000000 + index),
        "patienthealthsystemstayid": str(2000000 + index),
        "gender": r.choice(["Male", "Female"]),
        "age": str(age),
        "ethnicity": r.choice(["Group A", "Group B", "Group C"]),
        "hospitalid": str(100 + index % 9),
        "wardid": str(50 + index % 5),
        "apacheadmissiondx": r.choice(["DX-A", "DX-B", "DX-C"]),
        "admissionheight": str(round(r.uniform(148, 190), 1)),
        "hospitaladmittime24": f"{r.randrange(24):02d}:{r.randrange(60):02d}",
        "hospitaldischargeyear": "2025",
        "hospitaldischargelocation": r.choice(["Home", "Transfer", "Other"]),
        "hospitaldischargestatus": r.choice(["Alive", "Deceased"]),
        "admissionweight": str(round(r.uniform(44, 120), 1)),
        "dischargeweight": str(round(r.uniform(44, 120), 1)),
        "uniquepid": patient_id,
        "treatmentId": str(3000000 + index),
        "treatmentString": r.choice(["Medication", "Fluid therapy", "Observation"]),
        "physicalExamId": str(4000000 + index),
        "physicalExamPath": r.choice(["Vitals", "Respiratory", "Cardiac"]),
        "physicalExamValue": r.choice(["Normal", "Elevated", "Low"]),
        "diagnosisId": str(5000000 + index),
        "diagnosisString": r.choice(["DX-A", "DX-B", "DX-C"]),
        "pasthistoryid": str(6000000 + index),
        "pasthistorypath": "Past medical history",
        "pasthistoryvaluetext": r.choice(["Asthma", "Diabetes", "Hypertension", "None"]),
    }


def load_merged_csv(path: str) -> list[dict]:
    """Optional input: one row per person with all 26 fields joined in advance.
    Must be synthetic or properly de-identified; no real patient identifiers.
    """
    with Path(path).open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        missing = set(sum(FIELDS.values(), [])) - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"CSV missing fields: {sorted(missing)}")
        rows = list(reader)
    if not rows:
        raise ValueError("Empty dataset")
    if any(any(row.get(field) is None for field in sum(FIELDS.values(), [])) for row in rows):
        raise ValueError("One or more missing CSV cells. Clean the dataset before running.")
    return rows


def get_category_rows(category: str, size: int, seed: int, user_rows: list[dict] | None = None) -> list[dict]:
    if user_rows is not None and len(user_rows) < size:
        raise ValueError(f"CSV has {len(user_rows)} rows, cannot test size={size}")
    records = [user_rows[i] if user_rows is not None else synthetic_patient_row(i, seed) for i in range(size)]
    return [{field: row[field] for field in FIELDS[category]} for row in records]


def deidentify_record(category: str, record: dict) -> dict:
    """Illustrative suppression / generalization ONLY, not a formal anonymity guarantee."""
    if category == "personal":
        # Drop direct identifiers, hospital IDs and clinical free-text; bin numeric fields.
        age = int(record["age"])
        weight = float(record["admissionweight"])
        return {"age_decade": f"{age // 10 * 10}-{age // 10 * 10 + 9}",
                "weight_10kg_band": int(weight // 10) * 10}
    if category == "treatment":
        # Do not publish unique treatment or diagnosis IDs.
        return {"treatment_group": record["treatmentString"],
                "diagnosis_group": record["diagnosisString"]}
    if category == "history":
        # Synthetic demonstration only; a rare condition could be identifying.
        return {"history_group": record["pasthistoryvaluetext"]}
    raise ValueError(category)


def aggregate_query(category: str, records: list[dict]) -> tuple[str, int, int]:
    """One record per person, fixed predicate, substitution adjacency.
    For these count queries, global L1 sensitivity = 1.
    """
    if category == "personal":
        label = "count_age_ge_65"
        count = sum(int(row["age"]) >= 65 for row in records)
    elif category == "treatment":
        label = "count_diagnosis_DX_A"
        count = sum(row["diagnosisString"] == "DX-A" for row in records)
    elif category == "history":
        label = "count_history_asthma"
        count = sum(row["pasthistoryvaluetext"] == "Asthma" for row in records)
    else:
        raise ValueError(category)
    return label, int(count), 1
