"""Collect separate record perturbation results; no originals or perturbed individual values in combined output."""
import argparse, json, hashlib, statistics, math
from pathlib import Path
from run_csv_case import ROOT,read_csv,case_path
from run_live_privacy import write_csv
from record_perturbation import ATTRIBUTES,ATTR_METRICS,SENSITIVITY
from run_record_perturbation import PROTOCOL

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--input',type=Path,default=ROOT/'csv_results_record_perturbation');p.add_argument('--source-root',type=Path,default=ROOT/'csv_results_live_source');p.add_argument('--output',type=Path,default=ROOT/'csv_results_record_perturbation_combined');a=p.parse_args()
    cfg=json.loads((ROOT/'settings.json').read_text());cases=[];attrs=[];groups={};seen=set();hashes={};pauses=set()
    for f in sorted(a.input.rglob('COMPLETE.json')):
        d=f.parent;m=json.loads(f.read_text());r,=read_csv(d/'case_summary.csv');aa=read_csv(d/'attribute_summary.csv');rr=read_csv(d/'per_record.csv');n,t,e=int(r['records']),int(r['trial']),float(r['epsilon']);key=n,t,e
        if key in seen or n not in (10,100,250) or t not in range(1,6) or e not in cfg['epsilons']:raise ValueError(f'Invalid/duplicate case {d}')
        seen.add(key);src=case_path(a.source_root,'personal',n,t,'encrypted');sm=json.loads((src/'COMPLETE.json').read_text());sr,=read_csv(src/'case_summary.csv')
        if r['protocol_version']!=PROTOCOL or m['protocol_version']!=PROTOCOL or r['category']!='personal' or not sm.get('live_key_retained') or sr['verification_passed'].lower()!='true' or r['source_run_id']!=sm['run_id'] or m['source_run_id']!=sm['run_id'] or r['run_id']!=m['run_id'] or (m['records'],m['trial'],m['epsilon'])!=key or m['verified_payload_sha256']!=sm['verified_payload_sha256'] or m['dataset']['sha256']!=sm['dataset']['sha256'] or r['dataset_sha256']!=sm['dataset']['sha256'] or r['genesis_hash']!=sm['genesis_hash'] or r['contract_address'].lower()!=sr['contract_address'].lower() or int(r['pause_ms'])!=sm['pause_ms']:raise ValueError(f'Source link mismatch {d}')
        if r['verification_passed'].lower()!='true' or r['start_block']!=r['end_block'] or int(r['new_insert_transactions'])!=0 or int(r['fetch_successes'])!=n or len(rr)!=n or sorted(int(x['record_index']) for x in rr)!=list(range(n)) or any(x['verify_ok'].lower()!='true' for x in rr):raise ValueError(f'Invalid live records {d}')
        if m['excel_sha256']!=hashlib.sha256((d/'PRIVATE_Patient_Details_Export.xlsx').read_bytes()).hexdigest():raise ValueError(f'Workbook changed {d}')
        if float(r['sensitivity'])!=SENSITIVITY or len(aa)!=4 or {x['attribute'] for x in aa}!={x for x,_ in ATTRIBUTES}:raise ValueError(f'Invalid attributes {d}')
        for x in aa:
            if int(x['valid_count'])+int(x['missing_count'])!=n or not math.isclose(float(x['theoretical_variance']),2*(SENSITIVITY/e)**2):raise ValueError(f'Invalid summary {d}')
            if x['mse'] and not math.isclose(float(x['rmse'])**2,float(x['mse']),rel_tol=1e-10):raise ValueError(f'RMSE mismatch {d}')
            arow=dict(records=n,trial=t,epsilon=e,run_id=r['run_id'],**x);attrs.append(arow);groups.setdefault((n,e,x['attribute']),{})[t]=x
        if hashes.setdefault(n,r['dataset_sha256'])!=r['dataset_sha256']:raise ValueError('Mixed dataset hashes')
        pauses.add(int(r['pause_ms']));cases.append(r)
    if not cases:p.error('No completed record perturbation cases')
    if len(pauses)!=1:raise ValueError('Mixed delays')
    out=[]
    for (n,e,attr),ts in sorted(groups.items()):
        for metric in ATTR_METRICS:
            v={t:float(x[metric]) for t,x in ts.items() if x[metric]!=''};vv=list(v.values());out.append(dict(records=n,epsilon=e,attribute=attr,metric=metric,**{f'run_{i}':v.get(i,'') for i in range(1,6)},trials=len(v),mean=statistics.mean(vv) if vv else '',stddev=statistics.stdev(vv) if len(vv)>1 else '',status='COMPLETE' if len(v)==5 else 'PARTIAL'))
    performance=[]; pg={}
    for r in cases:pg.setdefault((int(r['records']),float(r['epsilon'])),{})[int(r['trial'])]=r
    metrics=['initialization_ms','rpc_latency_mean_ms','record_id_lookup_ms','fetch_rpc_total_ms','decryption_total_ms','verification_ms','fetch_phase_wall_ms','perturbation_ms','active_retrieval_and_perturbation_ms','stage_wall_ms','fetch_records_per_sec','fetch_sustained_records_per_sec','python_sampled_peak_rss_mib','python_cpu_elapsed_ms','python_cpu_pct_host_capacity','ganache_sampled_peak_rss_mib','ganache_cpu_elapsed_ms','ganache_cpu_pct_host_capacity','rpc_request_body_bytes','rpc_response_body_bytes','rpc_http_responses','excel_export_ms']
    for (n,e),ts in sorted(pg.items()):
        for metric in metrics:
            v={t:float(x[metric]) for t,x in ts.items()};vv=list(v.values());performance.append(dict(records=n,epsilon=e,metric=metric,**{f'run_{i}':v.get(i,'') for i in range(1,6)},trials=len(v),mean=statistics.mean(vv),stddev=statistics.stdev(vv) if len(vv)>1 else '',status='COMPLETE' if len(v)==5 else 'PARTIAL'))
    a.output.mkdir(parents=True,exist_ok=True);write_csv(a.output/'case_summary.csv',list(cases[0]),cases);write_csv(a.output/'attribute_summary.csv',['records','trial','epsilon','run_id','attribute']+ATTR_METRICS,attrs);write_csv(a.output/'attribute_five_run_summary.csv',list(out[0]),out);write_csv(a.output/'performance_five_run_summary.csv',list(performance[0]),performance)
    print(f'Collected {len(cases)}/105 record perturbation cases; {sum(int(r["records"]) for r in cases)}/12600 verified live reads; zero new insertions.')
if __name__=='__main__':main()
