"""Run ONE CSV benchmark trial, or offline DP for one completed encrypted trial.
Install into existing benchmark project. Never target the DPC-6 workspace.
"""
import argparse, csv, hashlib, json, math, platform, sys, traceback, uuid, statistics
from final_monitor import Monitor, BodyCounter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from benchmark import CASE_COLUMNS, RECORD_COLUMNS, check_artifacts, new_csv_writer, tick, ms, human_float
from csv_case_core import one_case
from csv_inputs import FILES, load, deidentify, aggregate
from crypto_utils import noisy_count, to_json_bytes
ROOT=Path(__file__).resolve().parents[1]
EXTRA=['dataset_sha256','unique_stays','empty_cells','privacy_unit','query_total_ms','pause_seconds','source_run_id','stage_wall_ms']

NEW_METRICS=['insert_phase_wall_ms','fetch_phase_wall_ms','insert_sustained_records_per_sec','fetch_sustained_records_per_sec','insert_rpc_mean_ms','encryption_mib_per_sec','decryption_mib_per_sec','initialization_ms','rpc_latency_mean_ms','rpc_request_body_bytes','rpc_response_body_bytes','rpc_http_responses','python_sampled_peak_rss_mib','python_cpu_elapsed_ms','python_cpu_pct_host_capacity','ganache_sampled_peak_rss_mib','ganache_cpu_elapsed_ms','ganache_cpu_pct_host_capacity','laplace_scale','anon_suppression_pct','anon_generalized_pct','anon_presence_recoded_pct','anon_direct_retention_pct','insert_success_pct','fetch_verification_pct','crypto_roundtrip_pct','privacy_python_sampled_peak_rss_mib','privacy_python_cpu_elapsed_ms','privacy_python_cpu_pct_host_capacity','privacy_stage_wall_ms']
EXTRA += ['protocol_version']+NEW_METRICS

def utc():return datetime.now(timezone.utc).isoformat()
def read_csv(p):
    with p.open(encoding='utf-8',newline='') as f:return list(csv.DictReader(f))
def save_json(p,d):p.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8')
def digest(rows):return hashlib.sha256(to_json_bytes(rows)).hexdigest()
def case_path(root,c,n,t,scenario):return root/c/str(n)/f'trial_{t:02d}'/scenario

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--category',required=True,choices=FILES)
    p.add_argument('--records',type=int,required=True,choices=(10,100,250))
    p.add_argument('--scenario',required=True,choices=('plaintext','encrypted','privacy'))
    p.add_argument('--trial',required=True,type=int,choices=range(1,6))
    p.add_argument('--csv',type=Path,help='Override default category CSV in data/csv')
    p.add_argument('--epsilon',type=float,help='Privacy only: omit to run all seven epsilon values')
    p.add_argument('--pause-ms',type=int,default=100,help='Pause after each separate insert or fetch, outside active timings')
    p.add_argument('--enable-transactions',action='store_true')
    p.add_argument('--export-samples',action='store_true',help='Save first 3 original/actual ciphertext/decrypted or de-identified examples locally; sensitive, do not share blindly')
    p.add_argument('--results-root',type=Path,default=ROOT/'csv_results_final')
    p.add_argument('--ganache-pid',type=int,help='PID of local Ganache RPC listener (required for blockchain cases)')
    p.add_argument('--retain-live-key',action='store_true',help='Save trial key with Windows DPAPI outside result folders (encrypted only)')
    p.add_argument('--check-only',action='store_true',help='Inspect CSV without connecting or writing')
    a=p.parse_args(); c,n,t=a.category,a.records,a.trial
    init_start=tick()
    if a.retain_live_key and a.scenario!='encrypted':p.error('--retain-live-key is encrypted only')
    if a.retain_live_key:
        from live_keys import require_windows
        require_windows()
    cfg=json.loads((ROOT/'settings.json').read_text(encoding='utf-8'))
    if a.pause_ms<0:p.error('--pause-ms must be nonnegative')
    eps=cfg['epsilons']
    if a.epsilon is not None and (a.scenario!='privacy' or a.epsilon not in eps):p.error('Select one configured epsilon for privacy only')
    rows,meta=load(c,n,a.csv or ROOT/'data'/'csv'/FILES[c][n])
    print('DATASET:',json.dumps(meta),flush=True)
    if a.check_only:return
    base_dir=case_path(a.results_root,c,n,t,a.scenario)
    if a.scenario=='privacy':
        # All and individual epsilon modes share per-epsilon paths. Never duplicate a completed observation.
        source=case_path(a.results_root,c,n,t,'encrypted')
        if not (source/'COMPLETE.json').is_file():p.error('Run the matching encrypted trial successfully first')
        m=json.loads((source/'COMPLETE.json').read_text(encoding='utf-8'))
        if m['dataset']['sha256']!=meta['sha256'] or m['verified_payload_sha256']!=digest(rows):p.error('CSV differs from the verified encrypted trial')
        orig=read_csv(source/'case_summary.csv')
        if len(orig)!=1 or orig[0]['verification_passed'].lower()!='true':p.error('Encrypted source trial not verified')
        orig=orig[0]
        if orig.get('protocol_version')!='final-v2':p.error('Encrypted source must be final-v2')
        eps=[a.epsilon] if a.epsilon is not None else eps
        # Offline privacy evaluation on the exact input previously recovered and verified by S2.
        for e in eps:
            dest=base_dir/f'eps_{e:g}'
            if (dest/'COMPLETE.json').exists():
                print(f'SKIP completed epsilon {e:g}');continue
            if dest.exists():p.error(f'Incomplete folder {dest}; rename it before retrying')
            dest.mkdir(parents=True)
            privacy_start=tick()
            with Monitor() as privacy_monitor:
                anon0=tick(); anon=[deidentify(c,r) for r in rows]; anon_ms=ms(tick()-anon0)
                fmt=tick(); json.dumps(anon,ensure_ascii=False); anon_fmt=ms(tick()-fmt)
                query0=tick(); label,exact,sens=aggregate(c,rows); qms=ms(tick()-query0)
                dp0=tick(); noisy,noise=noisy_count(exact,e,sens); dpms=ms(tick()-dp0)
                fmt=tick(); json.dumps({'query':label,'epsilon':e,'noisy_count':noisy}); dpfmt=ms(tick()-fmt)
            privacy_wall=ms(tick()-privacy_start)
            # Map source attributes to transformation classes; derived presence indicators are transformations, not direct retention.
            total={'personal':16,'treatment':8,'history':4}[c]; transformed={'personal':4,'treatment':3,'history':2}[c]
            rid=uuid.uuid4().hex
            case=dict(orig,run_id=rid,utc_timestamp=utc(),scenario='S3_ENCRYPTED_PRIVACY',epsilon=e,
                source_case='S2_ENCRYPTED',source_contract_address=orig['contract_address'],source_run_id=orig['run_id'],
                anon_total_ms=anon_ms,dp_total_ms=dpms,query_total_ms=qms,anon_json_display_ms=anon_fmt,dp_json_display_ms=dpfmt,
                total_anon_retrieve_display_ms=human_float(float(orig['fetch_rpc_total_ms'])+float(orig['decryption_total_ms'])+anon_ms+anon_fmt),
                total_dp_retrieve_display_ms=human_float(float(orig['fetch_rpc_total_ms'])+float(orig['decryption_total_ms'])+qms+dpms+dpfmt),
                privacy_query=label,privacy_sensitivity=sens,privacy_true_count=exact,privacy_noisy_count=human_float(noisy),privacy_noise=human_float(noise),
                privacy_abs_error=human_float(abs(noise)),privacy_sq_error=human_float(noise**2),privacy_relative_error_pct=human_float(abs(noise)/exact*100) if exact else '',
                privacy_theoretical_variance=human_float(2*(sens/e)**2),privacy_unit='ICU stay (not unique individual)',
                python_cpu_ms='',python_rss_mb_end='',stage_wall_ms='',
                notes='Offline replay on CSV hash and recovered-payload hash verified by S2; S2 chain metrics reused, not new observations. Combined times are sums of separate stages. Anonymization is illustrative suppression, not formal anonymity. True counts for internal evaluation only.')
            case.update(laplace_scale=sens/e,anon_suppression_pct=100*(total-transformed)/total,
                anon_generalized_pct=100*transformed/total if c=='personal' else 0,anon_presence_recoded_pct=100*transformed/total if c!='personal' else 0,anon_direct_retention_pct=0,privacy_stage_wall_ms=privacy_wall,
                **privacy_monitor.metrics('privacy_'))
            # The S2 resource and wall metrics are not fresh S3 measurements.
            for field in NEW_METRICS:
                if field.startswith(('python_','ganache_','rpc_')) or field in ('initialization_ms','insert_phase_wall_ms','fetch_phase_wall_ms','insert_sustained_records_per_sec','fetch_sustained_records_per_sec'):
                    case[field]=''
            with (dest/'case_summary.csv').open('w',encoding='utf-8',newline='') as f:
                w=csv.DictWriter(f,fieldnames=CASE_COLUMNS+EXTRA,extrasaction='ignore');w.writeheader();w.writerow(case)
            if a.export_samples:save_json(dest/'PRIVATE_display_samples.json',{'warning':'Local evaluation only; raw records are not anonymous','record_pairs':[{'original':r,'deidentified':z} for r,z in zip(rows[:3],anon[:3])],'dp_result':{'query':label,'epsilon':e,'true_count':exact,'noisy_count':noisy}})
            save_json(dest/'COMPLETE.json',{'run_id':rid,'source_run_id':orig['run_id'],'dataset':meta,'epsilon':e})
            print(f'COMPLETE privacy epsilon={e:g}: {dest}',flush=True)
        return
    if not a.enable_transactions:p.error('Add --enable-transactions after verifying new local workspace')
    if (base_dir/'COMPLETE.json').exists():p.error(f'Trial already complete: {base_dir}; choose another trial')
    if base_dir.exists():p.error(f'Incomplete folder {base_dir}; rename it before retrying')
    rpc=cfg['rpc_url']; parsed=urlparse(rpc)
    if parsed.scheme!='http' or parsed.hostname not in ('127.0.0.1','localhost','::1'):p.error('Only local HTTP Ganache RPC permitted')
    if not a.ganache_pid:p.error('Supply --ganache-pid for the RPC listener process')
    import psutil
    proc=psutil.Process(a.ganache_pid)
    try:
        listeners=[x for x in proc.net_connections(kind='tcp') if x.status==psutil.CONN_LISTEN and x.laddr.port==(parsed.port or 80)]
    except psutil.Error as exc:p.error(f'Cannot verify Ganache PID: {exc}')
    if not listeners:p.error('Specified PID does not listen on configured RPC port')
    from web3 import Web3
    counter=BodyCounter()
    w3=Web3(Web3.HTTPProvider(rpc,request_kwargs={'timeout':cfg['receipt_timeout_seconds']},session=counter.session()))
    if not w3.is_connected():p.error(f'Cannot connect to {rpc}')
    artifact=check_artifacts()[c]; account=w3.eth.accounts[cfg['account_index']]
    chain=int(w3.eth.chain_id); genesis=w3.eth.get_block(0)['hash'].hex()
    initial_block=w3.eth.block_number
    init_ms=ms(tick()-init_start)
    print(f'RPC {rpc}; chain ID {chain}; genesis {genesis}; block {initial_block}; sender {account}')
    print('WARNING: plaintext data can be read by anyone with chain access. Only use approved de-identified test data in isolated Ganache. No real identifiable records.')
    if input('Verify the separate AES192 test workspace (not NEWJBB), then type NEW GANACHE WORKSPACE: ').strip()!='NEW GANACHE WORKSPACE':p.error('Aborted; no writes')
    latencies=[]
    for _ in range(5):
        l0=tick();w3.eth.block_number;latencies.append(ms(tick()-l0))
    counter.reset()
    base_dir.mkdir(parents=True); rid=uuid.uuid4().hex
    scenario='S1_PLAINTEXT' if a.scenario=='plaintext' else 'S2_ENCRYPTED'
    manifest={'run_id':rid,'utc':utc(),'dataset':meta,'category':c,'records':n,'trial':t,'scenario':scenario,'pause_ms':a.pause_ms,
              'chain_id':chain,'genesis_hash':genesis,'initial_block':initial_block,'protocol_version':'final-v2','ganache_pid':a.ganache_pid,'ganache_process':proc.name(),'rpc_latency_samples_ms':latencies,'sample_interval_ms':50,'logical_cpu_count':psutil.cpu_count(logical=True),'host':platform.platform(),'python':platform.python_version(),
              'artifact':{k:artifact.get(k) for k in ('solc','sourceSha256','evmVersion')}}
    save_json(base_dir/'manifest.json',manifest)
    samples=[] if a.export_samples else None
    retained_keys=None
    if a.retain_live_key:
        from live_keys import save_key
        retained_keys={}
    try:
        start=tick()
        with Monitor(a.ganache_pid) as monitor, (base_dir/'per_record.csv').open('w',encoding='utf-8',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=RECORD_COLUMNS);writer.writeheader();f.flush()
            result,decoded=one_case(w3,account,artifact,c,scenario,n,t,rows,cfg['transaction_gas_limit'],cfg['receipt_timeout_seconds'],rid,chain,genesis,writer,f,samples,a.pause_ms/1000,retained_keys=retained_keys)
        if counter.calls==0:raise RuntimeError('RPC body capture unavailable; check Web3 session compatibility')
        measured=monitor.metrics()
        if not all(f'{name}_sampled_peak_rss_mib' in measured for name in ('python','ganache')):raise RuntimeError('Process monitoring failed during trial')
        result.update(protocol_version='final-v2',initialization_ms=init_ms,rpc_latency_mean_ms=statistics.mean(latencies),**measured,**counter.metrics())
        if digest(decoded)!=digest(rows):raise AssertionError('Decoded dataset digest mismatch')
        result.update(dataset_sha256=meta['sha256'],unique_stays=meta['unique_stays'],empty_cells=meta['empty_cells'],pause_seconds=a.pause_ms/1000,stage_wall_ms=ms(tick()-start))
        with (base_dir/'case_summary.csv').open('w',encoding='utf-8',newline='') as f:
            w=csv.DictWriter(f,fieldnames=CASE_COLUMNS+EXTRA,extrasaction='ignore');w.writeheader();w.writerow(result)
        if samples is not None:save_json(base_dir/'PRIVATE_display_samples.json',{'warning':'Local evaluation only; contains raw record examples','samples':samples})
        if retained_keys is not None:
            save_key(rid,c,retained_keys,result['contract_address'],genesis)
        save_json(base_dir/'COMPLETE.json',dict(manifest,verified_payload_sha256=digest(decoded),live_key_retained=retained_keys is not None))
    except BaseException:
        (base_dir/'ERROR.txt').write_text(traceback.format_exc(),encoding='utf-8');raise
    print('COMPLETE:',base_dir)
if __name__=='__main__':main()
