"""Read-only live S3, one fresh retrieval for every epsilon. No transactions or deployments."""
import argparse,csv,json,hashlib,statistics,time,uuid,traceback,platform
from pathlib import Path
from urllib.parse import urlparse
from benchmark import check_artifacts,tick,ms
from crypto_utils import decrypt_record,to_json_bytes,from_json_bytes,noisy_count
from csv_inputs import FILES,load,deidentify,aggregate
from final_monitor import Monitor,BodyCounter
from live_keys import load_key
from run_csv_case import ROOT,case_path,read_csv,save_json,digest,utc

LIVE_METRICS=['initialization_ms','rpc_latency_mean_ms','record_id_lookup_ms','fetch_rpc_total_ms','decryption_total_ms','verification_ms','fetch_phase_wall_ms','anon_total_ms','anon_json_display_ms','query_total_ms','dp_total_ms','dp_json_display_ms','privacy_stage_wall_ms','stage_wall_ms','total_anon_retrieve_display_ms','total_dp_retrieve_display_ms','fetch_records_per_sec','fetch_sustained_records_per_sec','python_sampled_peak_rss_mib','python_cpu_elapsed_ms','python_cpu_pct_host_capacity','ganache_sampled_peak_rss_mib','ganache_cpu_elapsed_ms','ganache_cpu_pct_host_capacity','rpc_request_body_bytes','rpc_response_body_bytes','rpc_http_responses','original_total_bytes','stored_total_bytes','new_insert_transactions','fetch_successes','fetch_verification_pct','crypto_roundtrip_pct','privacy_sensitivity','laplace_scale','privacy_true_count','privacy_noisy_count','privacy_noise','privacy_abs_error','privacy_sq_error','privacy_relative_error_pct','privacy_theoretical_variance','anon_suppression_pct','anon_generalized_pct','anon_presence_recoded_pct','anon_direct_retention_pct']
FIELDS=['protocol_version','run_id','utc_timestamp','category','contract','scenario','algorithm','records','trial','epsilon','dataset_sha256','source_run_id','contract_address','chain_id','genesis_hash','start_block','end_block','pause_ms','ganache_pid','privacy_query','privacy_unit','verification_passed']+LIVE_METRICS+['notes']
RECORD_FIELDS=['record_index','record_id_fragment','record_id_lookup_ms','fetch_rpc_ms','decrypt_ms','verification_ms','plain_bytes','stored_bytes','verify_ok']

def write_csv(path,fields,rows):
    with path.open('w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(rows)

def retrieve(contract,category,keys,expected,pause):
    start=tick();records=[];details=[]
    if contract.functions.getRecordCount().call()!=len(expected):raise ValueError('On-chain count mismatch')
    for i,original in enumerate(expected):
        t=tick();rid=contract.functions.getRecordIdAt(i).call();id_ms=ms(tick()-t)
        t=tick();cipher=bytes(contract.functions.getRecord(rid).call());fetch_ms=ms(tick()-t)
        t=tick();plain=decrypt_record(category,cipher,keys);dec_ms=ms(tick()-t)
        t=tick();row=from_json_bytes(plain)
        if plain!=to_json_bytes(original) or row!=original:raise ValueError(f'Payload mismatch at index {i}')
        ver_ms=ms(tick()-t);records.append(row)
        details.append(dict(record_index=i,record_id_fragment=bytes(rid).hex()[:12],record_id_lookup_ms=id_ms,fetch_rpc_ms=fetch_ms,decrypt_ms=dec_ms,verification_ms=ver_ms,plain_bytes=len(plain),stored_bytes=len(cipher),verify_ok=True))
        if (i+1)%10==0 or i+1==len(expected):print(f'  {i+1}/{len(expected)} live records verified',flush=True)
        if pause:time.sleep(pause)
    if digest(records)!=digest(expected):raise ValueError('Recovered dataset hash mismatch')
    return records,details,ms(tick()-start)

def evaluate(rows,c,e):
    start=tick();t=tick();anon=[deidentify(c,r) for r in rows];am=ms(tick()-t)
    t=tick();json.dumps(anon,ensure_ascii=False);af=ms(tick()-t)
    t=tick();label,exact,sens=aggregate(c,rows);qm=ms(tick()-t)
    t=tick();noisy,noise=noisy_count(exact,e,sens);dm=ms(tick()-t)
    t=tick();json.dumps({'query':label,'epsilon':e,'noisy_count':noisy});df=ms(tick()-t)
    total={'personal':16,'treatment':8,'history':4}[c];mapped={'personal':4,'treatment':3,'history':2}[c]
    return anon,dict(privacy_query=label,privacy_unit='ICU stay (not unique individual)',privacy_sensitivity=sens,laplace_scale=sens/e,privacy_true_count=exact,privacy_noisy_count=noisy,privacy_noise=noise,privacy_abs_error=abs(noise),privacy_sq_error=noise**2,privacy_relative_error_pct=abs(noise)/exact*100 if exact else '',privacy_theoretical_variance=2*(sens/e)**2,anon_total_ms=am,anon_json_display_ms=af,query_total_ms=qm,dp_total_ms=dm,dp_json_display_ms=df,privacy_stage_wall_ms=ms(tick()-start),anon_suppression_pct=100*(total-mapped)/total,anon_generalized_pct=100*mapped/total if c=='personal' else 0,anon_presence_recoded_pct=100*mapped/total if c!='personal' else 0,anon_direct_retention_pct=0)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--category',required=True,choices=FILES);p.add_argument('--records',required=True,type=int,choices=(10,100,250));p.add_argument('--trial',required=True,type=int,choices=range(1,6));p.add_argument('--epsilon',type=float);p.add_argument('--ganache-pid',required=True,type=int);p.add_argument('--pause-ms',type=int,default=100);p.add_argument('--source-root',type=Path,default=ROOT/'csv_results_live_source');p.add_argument('--results-root',type=Path,default=ROOT/'csv_results_live_privacy');p.add_argument('--csv',type=Path);p.add_argument('--export-samples',action='store_true');p.add_argument('--check-only',action='store_true');a=p.parse_args()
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
        dest=case_path(a.results_root,c,n,t,'privacy_live')/f'eps_{e:g}'
        if (dest/'COMPLETE.json').exists():print(f'SKIP completed epsilon {e:g}');continue
        if dest.exists():raise ValueError(f'Incomplete folder {dest}; move outside result tree before retrying')
        lat=[]
        for _ in range(5):
            q=tick();w3.eth.block_number;lat.append(ms(tick()-q))
        before=w3.eth.block_number;counter.reset();dest.mkdir(parents=True)
        run_id=uuid.uuid4().hex
        try:
            stage=tick()
            with Monitor(a.ganache_pid) as monitor:
                rows,details,fetchwall=retrieve(contract,c,keys,expected,a.pause_ms/1000)
                anon,privacy=evaluate(rows,c,e)
            wall=ms(tick()-stage);rpc_metrics=counter.metrics();after=w3.eth.block_number
            if after!=before:raise ValueError('Blockchain changed during read-only benchmark; stop concurrent transactions')
            measured=monitor.metrics()
            if not all(f'{name}_sampled_peak_rss_mib' in measured for name in ('python','ganache')) or not rpc_metrics['rpc_http_responses']:raise RuntimeError('Monitoring or RPC capture unavailable')
            sums={k:sum(r[k] for r in details) for k in ('record_id_lookup_ms','fetch_rpc_ms','decrypt_ms','verification_ms','plain_bytes','stored_bytes')}
            active=sums['record_id_lookup_ms']+sums['fetch_rpc_ms']+sums['decrypt_ms']
            result=dict(protocol_version='live-v1',run_id=run_id,utc_timestamp=utc(),category=c,contract=sr['contract'],scenario='S3_LIVE_PRIVACY',algorithm=sr['algorithm'],records=n,trial=t,epsilon=e,dataset_sha256=meta['sha256'],source_run_id=m['run_id'],contract_address=address,chain_id=chain,genesis_hash=genesis,start_block=before,end_block=after,pause_ms=a.pause_ms,ganache_pid=a.ganache_pid,verification_passed=True,initialization_ms=init_ms,rpc_latency_mean_ms=statistics.mean(lat),record_id_lookup_ms=sums['record_id_lookup_ms'],fetch_rpc_total_ms=sums['fetch_rpc_ms'],decryption_total_ms=sums['decrypt_ms'],verification_ms=sums['verification_ms'],fetch_phase_wall_ms=fetchwall,stage_wall_ms=wall,total_anon_retrieve_display_ms=active+privacy['anon_total_ms']+privacy['anon_json_display_ms'],total_dp_retrieve_display_ms=active+privacy['query_total_ms']+privacy['dp_total_ms']+privacy['dp_json_display_ms'],fetch_records_per_sec=n*1000/active,fetch_sustained_records_per_sec=n*1000/fetchwall,original_total_bytes=sums['plain_bytes'],stored_total_bytes=sums['stored_bytes'],new_insert_transactions=0,fetch_successes=n,fetch_verification_pct=100,crypto_roundtrip_pct=100,notes='Fresh read-only retrieval for each epsilon; active branch totals share retrieval and exclude pauses/verification; stage wall includes both branches; RPC bytes exclude final block check; initialization shared across eps in this invocation; true counts internal only; illustrative de-identification; no RBAC.',**privacy,**measured,**rpc_metrics)
            write_csv(dest/'case_summary.csv',FIELDS,[result]);write_csv(dest/'per_record.csv',RECORD_FIELDS,details)
            if a.export_samples:save_json(dest/'PRIVATE_display_samples.json',{'warning':'Internal approved evaluation only; do not release true counts or raw records','record_pairs':[{'original':r,'deidentified':z} for r,z in zip(rows[:3],anon[:3])],'dp_result':{k:privacy[k] for k in ('privacy_query','privacy_true_count','privacy_noisy_count','privacy_noise')}})
            save_json(dest/'manifest.json',{'dataset':meta,'source_run_id':m['run_id'],'source_contract_address':address,'protocol_version':'live-v1','run_id':run_id,'epsilon':e,'trial':t,'category':c,'records':n,'chain_id':chain,'genesis_hash':genesis,'start_block':before,'end_block':after,'pause_ms':a.pause_ms,'ganache_pid':a.ganache_pid,'logical_cpu_count':psutil.cpu_count(logical=True),'rpc_latency_samples_ms':lat,'sample_interval_ms':50,'host':platform.platform(),'python':platform.python_version(),'verified_payload_sha256':digest(rows)})
            save_json(dest/'COMPLETE.json',{'run_id':run_id,'source_run_id':m['run_id'],'dataset':meta,'epsilon':e,'verified_payload_sha256':digest(rows)})
        except BaseException:
            (dest/'ERROR.txt').write_text(traceback.format_exc(),encoding='utf-8');raise
        print(f'COMPLETE live privacy epsilon={e:g}: {dest}',flush=True)
if __name__=='__main__':main()
