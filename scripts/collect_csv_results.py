"""Combine completed sequential trials only; emit five-run tables and analysis inputs."""
import argparse,csv,json,math,statistics
from pathlib import Path
from benchmark import CASE_COLUMNS,RECORD_COLUMNS
from run_csv_case import EXTRA,ROOT,NEW_METRICS
from analyze import METRICS

def read(p):
    with p.open(encoding='utf-8',newline='') as f:return list(csv.DictReader(f))
def write(p,fields,rows):
    with p.open('w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore');w.writeheader();w.writerows(rows)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--input',type=Path,default=ROOT/'csv_results_final');p.add_argument('--output',type=Path,default=ROOT/'csv_results_final_combined');a=p.parse_args()
    cases=[];records=[];keys=set();hashes={};sources={};pauses=set()
    for marker in sorted(a.input.rglob('COMPLETE.json')):
        folder=marker.parent; rs=read(folder/'case_summary.csv'); meta=json.loads(marker.read_text(encoding='utf-8'))
        if len(rs)!=1:raise ValueError(f'Expected one case in {folder}')
        r=rs[0]
        if r.get('protocol_version')!='final-v2':raise ValueError(f'Non-final protocol in {folder}')
        k=(r['category'],r['records'],r['scenario'],r['epsilon'],r['trial'])
        if k in keys:raise ValueError(f'Duplicate case {k}')
        keys.add(k)
        if r['verification_passed'].lower()!='true':raise ValueError(f'Failed verification {folder}')
        d=(r['category'],r['records']); prev=hashes.setdefault(d,r['dataset_sha256'])
        if prev!=r['dataset_sha256'] or prev!=meta['dataset']['sha256']:raise ValueError(f'Inconsistent dataset {d}')
        if r['scenario']!='S3_ENCRYPTED_PRIVACY':
            pauses.add(float(r['pause_seconds']))
            rr=read(folder/'per_record.csv')
            if len(rr)!=int(r['records']) or any(z['verify_ok'].lower()!='true' or z['run_id']!=r['run_id'] for z in rr):raise ValueError(f'Invalid record results {folder}')
            records.extend(rr)
            if r['scenario']=='S2_ENCRYPTED':sources[r['run_id']]=r
        cases.append(r)
    if not cases:p.error('No completed trials found')
    if len(pauses)>1:raise ValueError('Mixed delay settings: collect only comparable final-v2 trials')
    for r in cases:
        if r['scenario']=='S3_ENCRYPTED_PRIVACY':
            s=sources.get(r['source_run_id'])
            if not s or any(r[k]!=s[k] for k in ('category','records','trial','dataset_sha256','contract_address','gas_insert_total','fetch_rpc_total_ms')):raise ValueError('Missing or inconsistent S2 source')
    a.output.mkdir(parents=True,exist_ok=True)
    write(a.output/'case_summary.csv',CASE_COLUMNS+EXTRA,cases);write(a.output/'per_record.csv',RECORD_COLUMNS,records)
    groups={}
    for r in cases:groups.setdefault((r['category'],r['scenario'],int(r['records']),r['epsilon']),{})[int(r['trial'])]=r
    out=[]
    metrics=list(dict.fromkeys(METRICS+NEW_METRICS+['deployment_ms','deployment_gas','gas_insert_total','original_total_bytes','calldata_total_bytes','prepare_total_ms','json_display_total_ms','query_total_ms','privacy_true_count','privacy_noisy_count','privacy_noise','privacy_abs_error','privacy_sq_error','privacy_relative_error_pct','privacy_sensitivity','privacy_theoretical_variance','anon_json_display_ms','dp_json_display_ms','stage_wall_ms']))
    for key, trials in sorted(groups.items()):
        for metric in metrics:
            values={i:float(r[metric]) for i,r in trials.items() if r.get(metric,'') not in ('',None)}
            if not values:continue
            vals=list(values.values());out.append(dict(zip(('category','scenario','records','epsilon'),key),metric=metric,**{f'run_{i}':values.get(i,'') for i in range(1,6)},trials=len(vals),mean=statistics.mean(vals),stddev=statistics.stdev(vals) if len(vals)>1 else '',status='COMPLETE' if len(vals)==5 else 'PARTIAL'))
    write(a.output/'five_run_results.csv',['category','scenario','records','epsilon','metric','run_1','run_2','run_3','run_4','run_5','trials','mean','stddev','status'],out)
    privacy=[]
    for key,trials in sorted(groups.items()):
        if key[1]!='S3_ENCRYPTED_PRIVACY':continue
        vals=[float(r['privacy_noise']) for r in trials.values()]
        privacy.append(dict(zip(('category','scenario','records','epsilon'),key),trials=len(vals),mean_noise=statistics.mean(vals),sample_variance=statistics.variance(vals) if len(vals)>1 else '',mae=statistics.mean(abs(x) for x in vals),rmse=math.sqrt(statistics.mean(x*x for x in vals)),theoretical_variance=next(iter(trials.values()))['privacy_theoretical_variance'],status='COMPLETE' if len(vals)==5 else 'PARTIAL'))
    write(a.output/'privacy_five_run_summary.csv',['category','scenario','records','epsilon','trials','mean_noise','sample_variance','mae','rmse','theoretical_variance','status'],privacy)
    print(f'Collected {len(cases)}/405 completed cases; {len(records)}/10800 verified chain records.')
    print('Output:',a.output,'; S3 shares S2 chain measurements. No partial trial included.')
if __name__=='__main__':main()
