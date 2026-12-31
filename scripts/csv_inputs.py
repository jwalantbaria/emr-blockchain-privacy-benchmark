"""Separate category files, exact row order, no silent imputation. Stay-level DP."""
import csv, hashlib, math, re
from pathlib import Path
from datasets import PERSONAL_FIELDS
FILES = {
    'personal': {n:f'cleaned_patient{n}.csv' for n in (10,100,250)},
    'treatment': {n:f'treatment-{n}.csv' for n in (10,100,250)},
    'history': {10:'cleaned_pastHistory_batch_10_0.csv',100:'cleaned_pastHistory_batch_100_1.csv',250:'cleaned_pastHistory_batch_250_2.csv'}
}
FIELDS = {'personal': PERSONAL_FIELDS,
          'treatment': ['treatmentid','patientunitstayid','treatmentstring','physicalexamid','physicalexampath','physicalexamvalue','diagnosisid','diagnosisstring'],
          'history': ['pasthistoryid','patientunitstayid','pasthistorypath','pasthistoryvaluetext']}

def load(category,n,path):
    path=Path(path)
    original=path.read_bytes()
    with path.open(encoding='utf-8-sig',newline='') as f:
        reader=csv.DictReader(f)
        if len(reader.fieldnames or [])!=len(FIELDS[category]) or set(reader.fieldnames or [])!=set(FIELDS[category]):
            raise ValueError(f'CSV header mismatch for {category}: {reader.fieldnames}')
        rows=list(reader)
    if len(rows)!=n or any(None in r or any(v is None for v in r.values()) or not r['patientunitstayid'].strip() for r in rows):
        raise ValueError(f'Expected exactly {n} well-formed rows and nonempty patientunitstayid')
    return rows, {'filename':path.name,'sha256':hashlib.sha256(original).hexdigest(), 'rows':n,
                  'unique_stays':len({r['patientunitstayid'] for r in rows}),
                  'empty_cells':sum(not v.strip() for r in rows for v in r.values())}

def number(s):
    try:
        v=float(s)
        return v if math.isfinite(v) else None
    except (ValueError,TypeError): return None

def band(s,width):
    x=number(s)
    if x is None:return 'missing/unknown'
    a=math.floor(x/width)*width
    return f'{a:g}–<{a+width:g}'

def deidentify(category,r):
    # Illustrative field suppression; no formal anonymity claim. Drop all identifiers,
    # exact times and clinical free text. These are intentionally coarse derived views.
    if category=='personal':
        return {'age_band':band(r['age'],10),'admission_weight_band_kg':band(r['admissionweight'],10),
                'height_band_cm':band(r['admissionheight'],10),'discharge_weight_band_kg':band(r['dischargeweight'],10)}
    if category=='treatment':
        return {'treatment_record_present':bool(r['treatmentstring'].strip()),'diagnosis_record_present':bool(r['diagnosisstring'].strip()),'physical_exam_record_present':bool(r['physicalexampath'].strip())}
    return {'history_record_present':bool(r['pasthistoryvaluetext'].strip()),'history_category_present':bool(r['pasthistorypath'].strip())}

def aggregate(category,rows):
    # Add/remove ALL rows of one ICU stay; count each matching stay once.
    if category=='personal':
        label='distinct_stays_age_ge_65'
        def predicate(r):
            age=number(r['age']);return age is not None and age>=65
    elif category=='treatment':
        label='distinct_stays_diagnosis_contains_diabetes'
        def predicate(r):return 'diabetes' in r['diagnosisstring'].casefold()
    else:
        label='distinct_stays_history_contains_diabetes'
        def predicate(r):return 'diabetes' in (r['pasthistorypath']+' '+r['pasthistoryvaluetext']).casefold()
    return label,len({r['patientunitstayid'] for r in rows if predicate(r)}),1
