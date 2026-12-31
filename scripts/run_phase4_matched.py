"""Matched AES-only benchmark. Default is read-only preflight; execution requires authorization.
Runs on the credentialed researcher's Windows computer. No source rows exported.
Raw metrics, manifests and run logs go to a private, non-OneDrive local output path.
"""
import argparse, collections, csv, datetime as dt, hashlib, json, os, re, subprocess, sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
PLAN=Path(os.environ.get('EMR_RUN_PLAN', str(Path(os.environ['LOCALAPPDATA'])/'EMR_Paper1_Reproduction'/'LOCAL_RUN_PLAN.json')))
ORIGINAL=Path(os.environ.get('EMR_DATA_DIR', str(Path(os.environ['LOCALAPPDATA'])/'EMR_Paper1_Reproduction'/'inputs')))
ALGORITHMS={'personal':'AES-256-GCM','treatment':'AES-192-GCM','history':'AES-128-GCM'}

def check(cond,msg):
    if not cond: raise RuntimeError(msg)

def read_json(p): return json.loads(p.read_text(encoding='utf-8-sig'))
def stamp(): return dt.datetime.now(dt.timezone.utc).isoformat()

def matches(plan):
    data={}
    for entry in plan['datasets']:
        name=entry['filename']
        check(Path(name).name==name,'Unexpected input file name')
        f=ORIGINAL/name
        h=hashlib.sha256(f.read_bytes()).hexdigest()
        check(h==entry['sha256'],f'Input fingerprint mismatch: {name}')
        data[entry['category'],entry['records']]=f
    check(len(data)==9,'Expected 9 original inputs')
    return data

def verify_chain(plan,pid_override=None):
    import psutil
    from web3 import Web3
    w=Web3(Web3.HTTPProvider(plan['rpc_url'],request_kwargs={'timeout':5}))
    check(w.is_connected(),'New Ganache workspace not running')
    check(w.eth.chain_id==plan['chain_id'] and w.eth.get_block(0)['hash'].hex()==plan['genesis'],'Wrong Ganache chain or genesis')
    listeners=[c for c in psutil.net_connections(kind='tcp') if c.status==psutil.CONN_LISTEN and c.laddr.port==7546]
    check(bool(listeners),'No port 7546 listener found')
    check(all(c.laddr.ip in ('127.0.0.1','::1') for c in listeners),'RPC is not loopback-only; restrict Ganache server before using controlled data')
    pids={c.pid for c in listeners if c.pid}
    check(len(pids)==1,'Cannot identify single Ganache process')
    pid=pids.pop()
    check(pid_override is None or pid==pid_override,'Ganache PID differs')
    check('ganache' in psutil.Process(pid).name().lower() or (plan.get('dataset_source')=='synthetic' and 'node' in psutil.Process(pid).name().lower()),'Port 7546 process is not Ganache')
    return pid,w.eth.block_number

def case_path(out,stage,c,n,t,e=None):
    base=out/stage/c/str(n)/f'trial_{t:02d}'
    if stage=='S1': return base/'plaintext'
    if stage=='S2': return base/'encrypted'
    return base/'privacy_live'/f'eps_{e:g}'

def verified(p,stage,c,n,t,plan,e=None):
    marker=p/'COMPLETE.json'
    if not marker.exists(): return False
    with (p/'case_summary.csv').open(encoding='utf-8-sig',newline='') as f: rows=list(csv.DictReader(f))
    check(len(rows)==1,f'Invalid completed summary: {p}')
    r=rows[0]; entry=next(x for x in plan['datasets'] if (x['category'],x['records'])==(c,n))
    check(r['verification_passed'].lower()=='true' and r['category']==c and int(r['records'])==n and int(r['trial'])==t,f'Invalid completed case: {p}')
    check(r['algorithm']==('NONE' if stage=='S1' else ALGORITHMS[c]),f'Wrong algorithm: {p}')
    check(r['dataset_sha256']==entry['sha256'] and r['genesis_hash']==plan['genesis'] and int(r['chain_id'])==plan['chain_id'],f'Input/chain mismatch: {p}')
    if stage=='S3':
        check(float(r['epsilon'])==e and r['start_block']==r['end_block'] and int(r['new_insert_transactions'])==0,f'Invalid live S3: {p}')
        source=case_path(p.parents[5],'S2',c,n,t)
        check((source/'COMPLETE.json').is_file() and r['source_run_id']==read_json(source/'COMPLETE.json')['run_id'],f'Wrong S2 source link: {p}')
    return True

def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('--execute',action='store_true',help='Launch full benchmark AFTER confirmed authorization')
    a.add_argument('--run-id',default='AES192_MATCHED_01',help='Local private run folder; same ID resumes completed cases')
    a.add_argument('--ganache-pid',type=int)
    args=a.parse_args()
    check(re.fullmatch(r'[A-Za-z0-9_-]{1,64}',args.run_id),'Invalid run ID')
    plan=read_json(PLAN)
    cfg=read_json(ROOT/'settings.json')
    check(cfg['rpc_url']==plan['rpc_url'] and cfg['epsilons']==plan['epsilons'],'Configuration drift')
    check(cfg['dataset_sizes']==[10,100,250] and cfg['trials']==5 and plan['pause_ms']==100,'Workload drift')
    dat=matches(plan)
    count=collections.Counter()
    for j in plan['jobs']: count[j['stage']]+=len(j['epsilons']) if j['stage']=='S3' else 1
    check(dict(count)==plan['expected_cases'],'Plan count mismatch')
    pid,block=verify_chain(plan,args.ganache_pid)
    local=Path(os.environ['LOCALAPPDATA']).resolve()
    out=(Path(os.environ.get('EMR_PRIVATE_ROOT', str(local/'EMR_Paper1_Reproduction')))/args.run_id).resolve()
    check(out.is_relative_to(local) and not out.is_relative_to(ROOT.parent),'Output path is not isolated')
    print('Preflight PASS: nine matching fingerprints; 405 planned cases; chain verified.')
    print('100 ms pause; 45 S1, 45 S2, 315 live S3; Ganache PID',pid,'block',block)
    print('Private local result root:',out)
    if not args.execute:
        print('Read-only preflight only. No new experimental transactions.');return
    print('S1 writes plaintext. Use a fresh isolated loopback chain. For restricted data, obtain authorization and verify the data use agreement before execution.')
    check(input('Type AUTHORIZED LOCAL BENCHMARK to begin: ').strip()=='AUTHORIZED LOCAL BENCHMARK','Execution not authorized')
    out.mkdir(parents=True,exist_ok=True)
    pin=out/'RUN_PLAN.json'
    if pin.exists(): check(read_json(pin)==plan,'Run ID is associated with a different plan')
    else:
        with pin.open('x',encoding='utf-8') as f: json.dump(plan,f,indent=2)
    logdir=out/'logs';logdir.mkdir(exist_ok=True)
    for i,j in enumerate(plan['jobs'],1):
        stage,c,n,t=j['stage'],j['category'],j['records'],j['trial']
        target_eps=j['epsilons'] if stage=='S3' else [None]
        pending=[]
        for e in target_eps:
            d=case_path(out,stage,c,n,t,e)
            if verified(d,stage,c,n,t,plan,e): continue
            check(not d.exists(),f'Incomplete prior case: {d}. Inspect and archive separately before retrying.')
            pending.append(e)
        if not pending:
            print(f'[{i}/{len(plan["jobs"])}] SKIP verified {stage} {c} {n} trial {t}',flush=True);continue
        active_pid,_=verify_chain(plan,pid)
        common=['--category',c,'--records',str(n),'--trial',str(t),'--csv',str(dat[c,n]),'--ganache-pid',str(active_pid),'--pause-ms','100']
        if stage=='S3':
            s2=case_path(out,'S2',c,n,t)
            check(verified(s2,'S2',c,n,t,plan),'Missing matching S2')
            cmd=[sys.executable,'-B',str(ROOT/'scripts'/'run_live_privacy.py'),*common,'--source-root',str(out/'S2'),'--results-root',str(out/'S3')]
            if not j.get('all_remaining'):
                check(len(pending)==1,'Unexpected single epsilon job')
                cmd+=['--epsilon',str(pending[0])]
            stdin=None
        else:
            cmd=[sys.executable,'-B',str(ROOT/'scripts'/'run_csv_case.py'),*common,'--scenario','plaintext' if stage=='S1' else 'encrypted','--results-root',str(out/stage),'--enable-transactions']
            if stage=='S2': cmd+=['--retain-live-key']
            stdin='NEW GANACHE WORKSPACE\n'
        log=logdir/f'{i:03d}_{stage}_{c}_{n}_t{t}_{dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f")}.log'
        print(f'[{i}/{len(plan["jobs"])}] Start {stage} {c} {n} trial {t}',flush=True)
        with log.open('x',encoding='utf-8') as f:
            f.write(stamp()+'\n');f.flush()
            r=subprocess.run(cmd,cwd=ROOT,input=stdin,text=True,stdout=f,stderr=subprocess.STDOUT)
        check(r.returncode==0,f'Job failed; see local log {log}')
        for e in target_eps:
            check(verified(case_path(out,stage,c,n,t,e),stage,c,n,t,plan,e),'Completed result verification failed')
        print(f'[{i}/{len(plan["jobs"])}] PASS',flush=True)
    actual={s:len(list((out/s).rglob('COMPLETE.json'))) for s in plan['expected_cases']}
    check(actual==plan['expected_cases'],f'Unexpected completions: {actual}')
    print('COMPLETE:',actual,flush=True)

if __name__=='__main__':
    main()
