"""Generate fictional CSVs only, using the existing synthetic generator."""
import argparse,csv
from pathlib import Path
from datasets import synthetic_patient_row
from csv_inputs import FILES,FIELDS
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--output',type=Path,required=True);a=ap.parse_args()
    a.output.mkdir(parents=True,exist_ok=False)
    mapping={'treatmentid':'treatmentId','treatmentstring':'treatmentString','physicalexamid':'physicalExamId','physicalexampath':'physicalExamPath','physicalexamvalue':'physicalExamValue','diagnosisid':'diagnosisId','diagnosisstring':'diagnosisString'}
    for c,entries in FILES.items():
        for n,name in entries.items():
            with (a.output/name).open('x',newline='',encoding='utf-8') as f:
                w=csv.DictWriter(f,fieldnames=FIELDS[c]);w.writeheader()
                for i in range(n):
                    r=synthetic_patient_row(i,20261121)
                    row={k:r[mapping.get(k,k)] for k in FIELDS[c]}
                    if c=='treatment' and i%3==0:row['diagnosisstring']='Synthetic diabetes example'
                    w.writerow(row)
    print('Nine fictional CSV inputs generated. No clinical data used.')
if __name__=='__main__':main()
