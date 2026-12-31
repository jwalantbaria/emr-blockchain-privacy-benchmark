"""Supplemental DPC-6-compatible live record perturbation. Read-only. Existing S3 results untouched."""
import argparse,json,statistics,uuid,traceback,platform,hashlib
from pathlib import Path
from urllib.parse import urlparse
from benchmark import check_artifacts,tick,ms
from crypto_utils import decrypt_record,to_json_bytes
from csv_inputs import FILES,load
from final_monitor import Monitor,BodyCounter
from live_keys import load_key
from run_csv_case import ROOT,case_path,read_csv,save_json,digest,utc
from run_live_privacy import retrieve,write_csv,RECORD_FIELDS
from record_perturbation import perturb,export_excel,HEADERS,ATTR_METRICS,SENSITIVITY,WARNING

PROTOCOL='record-perturbation-v1'
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--category',required=True,choices=('personal',));p.add_argument('--records',required=True,type=int,choices=(10,100,250));p.add_argument('--trial',required=True,type=int,choices=range(1,6));p.add_argument('--epsilon',type=float);p.add_argument('--ganache-pid',required=True,type=int);p.add_argument('--pause-ms',type=int,default=100);p.add_argument('--source-root',type=Path,default=ROOT/'csv_results_live_source');p.add_argument('--results-root',type=Path,default=ROOT/'csv_results_record_perturbation');p.add_argument('--csv',type=Path);p.add_argument('--check-only',action='store_true');a=p.parse_args()
    import xlsxwriter  # fail before contacting Ganache if dependency missing
    start=tick();c,n,t=a.category,a.records,a.trial;cfg=json.loads((ROOT/'settings.json').read_text());eps=cfg['epsilons']
    if a.epsilon is not None and a.epsilon not in eps:p.error('Choose a configured epsilon')
    if a.pause_ms<0:p.error('Invalid pause')
    if a.epsilon is not None:eps=[a.epsilon]
    expected,meta=load(c,n,a.csv or ROOT/'data'/'csv'/FILES[c][n]);source=case_path(a.source_root,c,n,t,'encrypted')
    m=json.loads((source/'COMPLETE.json').read_text());sr=read_csv(source/'case_summary.csv')
    if len(sr)!=1:raise ValueError('Invalid source summary')
    sr=sr[0]
    if not m.get('live_key_retained') or m.get('protocol_version')!='final-v2' or sr['scenario']!='S2_ENCRYPTED' or sr['verification_passed'].lower()!='true' or sr['run_id']!=m['run_id'] or (m['category'],m['records'],m['trial'])!=(c,n,t):raise ValueError('Source is not a verified live-key S2 trial')
    from datasets import ALGORITHMS
    if sr.get('algorithm')!=ALGORITHMS[c]:raise ValueError('Source algorithm is not the new AES configuration')
    if m['dataset']['sha256']!=meta['sha256'] or m['verified_payload_sha256']!=digest(expected) or sr['dataset_sha256']!=meta['sha256']:raise ValueError('Source CSV mismatch')
    if m['pause_ms']!=a.pause_ms:p.error('Use the same pause as source S2')
    rpc=cfg['rpc_url'];url=urlparse(rpc)
    if url.scheme!='http' or url.hostname not in ('localhost','127.0.0.1','::1'):p.error('Local Ganache only')
    import psutil
    proc=psutil.Process(a.ganache_pid)
    if not any(x.status==psutil.CONN_LISTEN and x.laddr.port==(url.port or 80) for x in proc.net_connections(kind='tcp')):p.error('Wrong RPC listener PID')
    from web3 import Web3
    counter=BodyCounter();w3=Web3(Web3.HTTPProvider(rpc,request_kwargs={'timeout':cfg['receipt_timeout_seconds']},session=counter.session()))
    if not w3.is_connected():raise RuntimeError('Ganache connection failed')
    genesis=w3.eth.get_block(0)['hash'].hex();chain=int(w3.eth.chain_id)
    if genesis!=m['genesis_hash'] or chain!=m['chain_id']:raise ValueError('Wrong blockchain workspace: genesis or chain mismatch')
    artifact=check_artifacts()[c]
    if any(artifact.get(k)!=m['artifact'].get(k) for k in ('solc','sourceSha256','evmVersion')):raise ValueError('Artifact differs from source')
    address=Web3.to_checksum_address(sr['contract_address'])
    if not w3.eth.get_code(address):raise ValueError('Source contract no longer exists on this chain')
    keys=load_key(m['run_id'],c,address,genesis);contract=w3.eth.contract(address=address,abi=artifact['abi'])
    init_ms=ms(tick()-start)
    if a.check_only:
        if contract.functions.getRecordCount().call()!=n:raise ValueError('Wrong source record count')
        r=contract.functions.getRecordIdAt(0).call();plain=decrypt_record(c,bytes(contract.functions.getRecord(r).call()),keys)
        if plain!=to_json_bytes(expected[0]):raise ValueError('First record mismatch')
        print('CHECK PASSED: workspace, source, key and first live record verified. No transactions.');return
    for e in eps:
        dest=case_path(a.results_root,c,n,t,'record_perturbation')/f'eps_{e:g}'
        if (dest/'COMPLETE.json').exists():print(f'SKIP completed epsilon {e:g}');continue
        if dest.exists():raise ValueError(f'Incomplete folder {dest}; move outside result tree before retrying')
        lat=[]
        for _ in range(5):
            q=tick();w3.eth.block_number;lat.append(ms(tick()-q))
        before=w3.eth.block_number;counter.reset();dest.mkdir(parents=True);run_id=uuid.uuid4().hex
        try:
            stage=tick()
            with Monitor(a.ganache_pid) as monitor:
                rows,details,fetchwall=retrieve(contract,c,keys,expected,a.pause_ms/1000)
                q=tick();table,stats=perturb(rows,e);perturb_ms=ms(tick()-q)
            wall=ms(tick()-stage);rpc_metrics=counter.metrics();after=w3.eth.block_number
            if after!=before:raise ValueError('Blockchain changed during read-only experiment')
            measured=monitor.metrics()
            if not all(f'{name}_{metric}' in measured for name in ('python','ganache') for metric in ('sampled_peak_rss_mib','cpu_elapsed_ms','cpu_pct_host_capacity')) or not rpc_metrics['rpc_http_responses']:raise RuntimeError('Monitoring unavailable')
            sums={k:sum(r[k] for r in details) for k in ('record_id_lookup_ms','fetch_rpc_ms','decrypt_ms','verification_ms','plain_bytes','stored_bytes')}
            active=sums['record_id_lookup_ms']+sums['fetch_rpc_ms']+sums['decrypt_ms']
            result=dict(protocol_version=PROTOCOL,run_id=run_id,utc_timestamp=utc(),category=c,records=n,trial=t,epsilon=e,sensitivity=SENSITIVITY,laplace_scale=SENSITIVITY/e,dataset_sha256=meta['sha256'],source_run_id=m['run_id'],contract_address=address,chain_id=chain,genesis_hash=genesis,start_block=before,end_block=after,pause_ms=a.pause_ms,ganache_pid=a.ganache_pid,verification_passed=True,fetch_successes=n,new_insert_transactions=0,initialization_ms=init_ms,rpc_latency_mean_ms=statistics.mean(lat),record_id_lookup_ms=sums['record_id_lookup_ms'],fetch_rpc_total_ms=sums['fetch_rpc_ms'],decryption_total_ms=sums['decrypt_ms'],verification_ms=sums['verification_ms'],fetch_phase_wall_ms=fetchwall,perturbation_ms=perturb_ms,active_retrieval_and_perturbation_ms=active+perturb_ms,stage_wall_ms=wall,fetch_records_per_sec=n*1000/active,fetch_sustained_records_per_sec=n*1000/fetchwall,original_total_bytes=sums['plain_bytes'],stored_total_bytes=sums['stored_bytes'],**measured,**rpc_metrics)
            q=tick();book=dest/'PRIVATE_Patient_Details_Export.xlsx';export_excel(book,table,stats,result);result['excel_export_ms']=ms(tick()-q)
            write_csv(dest/'case_summary.csv',list(result),[result]);write_csv(dest/'attribute_summary.csv',['attribute']+ATTR_METRICS,stats);write_csv(dest/'per_record.csv',RECORD_FIELDS,details)
            save_json(dest/'manifest.json',dict(protocol_version=PROTOCOL,run_id=run_id,dataset=meta,source_run_id=m['run_id'],contract_address=address,verified_payload_sha256=digest(rows),epsilon=e,sensitivity=SENSITIVITY,trial=t,records=n,category=c,chain_id=chain,genesis_hash=genesis,pause_ms=a.pause_ms,start_block=before,end_block=after,ganache_pid=a.ganache_pid,rpc_latency_samples_ms=lat,host=platform.platform(),warning=WARNING))
            save_json(dest/'COMPLETE.json',dict(protocol_version=PROTOCOL,run_id=run_id,source_run_id=m['run_id'],dataset=meta,verified_payload_sha256=digest(rows),epsilon=e,trial=t,records=n,excel_sha256=hashlib.sha256(book.read_bytes()).hexdigest()))
        except BaseException:
            (dest/'ERROR.txt').write_text(traceback.format_exc(),encoding='utf-8');raise
        print(f'COMPLETE record perturbation epsilon={e:g}: {dest}',flush=True)
if __name__=='__main__':main()
