"""Collect only fresh S3 live cases; never pool with offline S3 or count extra writes."""
import argparse,statistics,math,json
from pathlib import Path
from run_live_privacy import ROOT,FIELDS,LIVE_METRICS,RECORD_FIELDS,write_csv,read_csv,case_path

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--input',type=Path,default=ROOT/'csv_results_live_privacy');p.add_argument('--source-root',type=Path,default=ROOT/'csv_results_live_source');p.add_argument('--output',type=Path,default=ROOT/'csv_results_live_combined');a=p.parse_args()
    cases=[];per=[];groups={};hashes={};pauses=set();seen=set();cfg=json.loads((ROOT/'settings.json').read_text())
    for marker in sorted(a.input.rglob('COMPLETE.json')):
        folder=marker.parent;m=json.loads(marker.read_text());r,=read_csv(folder/'case_summary.csv');rr=read_csv(folder/'per_record.csv');c,n,t=r['category'],int(r['records']),int(r['trial']);e=float(r['epsilon']);key=(c,n,e)
        if e not in cfg['epsilons'] or t not in range(1,6) or n not in (10,100,250) or c not in ('personal','treatment','history'):raise ValueError('Invalid case dimensions')
        if (*key,t) in seen:raise ValueError('Duplicate case')
        seen.add((*key,t));sdir=case_path(a.source_root,c,n,t,'encrypted');sm=json.loads((sdir/'COMPLETE.json').read_text());s,=read_csv(sdir/'case_summary.csv')
        if not sm.get('live_key_retained') or s['verification_passed'].lower()!='true' or r['source_run_id']!=sm['run_id'] or r['contract_address'].lower()!=s['contract_address'].lower() or m['verified_payload_sha256']!=sm['verified_payload_sha256'] or m['dataset']['sha256']!=r['dataset_sha256'] or r['dataset_sha256']!=sm['dataset']['sha256'] or r['chain_id']!=str(sm['chain_id']) or r['genesis_hash']!=sm['genesis_hash'] or r['run_id']!=m['run_id'] or m['source_run_id']!=sm['run_id'] or float(m['epsilon'])!=e:raise ValueError(f'Invalid source link {folder}')
        if r['protocol_version']!='live-v1' or r['scenario']!='S3_LIVE_PRIVACY' or r['verification_passed'].lower()!='true' or r['start_block']!=r['end_block'] or int(r['new_insert_transactions'])!=0 or len(rr)!=n or int(r['fetch_successes'])!=n or any(x['verify_ok'].lower()!='true' for x in rr) or sorted(int(x['record_index']) for x in rr)!=list(range(n)):raise ValueError(f'Invalid live results {folder}')
        if hashes.setdefault((c,n),r['dataset_sha256'])!=r['dataset_sha256']:raise ValueError('Mixed datasets')
        if int(r['pause_ms'])!=sm['pause_ms']:raise ValueError('Source pause mismatch')
        pauses.add(int(r['pause_ms']));cases.append(r);groups.setdefault(key,{})[t]=r
        per.extend(dict(run_id=r['run_id'],category=c,records=n,trial=t,epsilon=e,**x) for x in rr)
    if not cases:p.error('No completed live cases')
    if len(pauses)>1:raise ValueError('Mixed pause settings')
    stats=[];privacy=[]
    for (c,n,e),trials in sorted(groups.items()):
        base=dict(category=c,records=n,epsilon=e)
        for metric in LIVE_METRICS:
            values={i:float(r[metric]) for i,r in trials.items() if r[metric]!=''}
            if not values:continue
            vals=list(values.values());stats.append(dict(**base,metric=metric,**{f'run_{i}':values.get(i,'') for i in range(1,6)},trials=len(vals),mean=statistics.mean(vals),stddev=statistics.stdev(vals) if len(vals)>1 else '',status='COMPLETE' if len(vals)==5 else 'PARTIAL'))
        noises=[float(r['privacy_noise']) for r in trials.values()];privacy.append(dict(**base,trials=len(noises),mean_noise=statistics.mean(noises),sample_variance=statistics.variance(noises) if len(noises)>1 else '',mae=statistics.mean(abs(x) for x in noises),rmse=math.sqrt(statistics.mean(x*x for x in noises)),theoretical_variance=next(iter(trials.values()))['privacy_theoretical_variance'],status='COMPLETE' if len(noises)==5 else 'PARTIAL'))
    a.output.mkdir(parents=True,exist_ok=True);write_csv(a.output/'case_summary.csv',FIELDS,cases);write_csv(a.output/'per_record.csv',['run_id','category','records','trial','epsilon']+RECORD_FIELDS,per);write_csv(a.output/'five_run_results.csv',['category','records','epsilon','metric','run_1','run_2','run_3','run_4','run_5','trials','mean','stddev','status'],stats);write_csv(a.output/'privacy_five_run_summary.csv',['category','records','epsilon','trials','mean_noise','sample_variance','mae','rmse','theoretical_variance','status'],privacy)
    print(f'Collected {len(cases)}/315 live privacy cases; {len(per)}/37800 verified live reads; zero new insertions in S3.')
    print('Live S3 only; S1/S2 and offline S3 are separate results. Output:',a.output)
if __name__=='__main__':main()
