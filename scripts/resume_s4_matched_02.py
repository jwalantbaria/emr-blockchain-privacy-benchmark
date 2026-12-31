"""Matched AES-only S4 benchmark. Historical orchestration adapted for a local reproduction workspace."""
import argparse,csv,json,subprocess,sys,os,hashlib,collections,shutil
from pathlib import Path
from run_phase4_matched import ROOT,PLAN,read_json,verify_chain,verified,matches,case_path as source_path,check
from run_csv_case import case_path

def main():
    a=argparse.ArgumentParser();a.add_argument('--execute',action='store_true');args=a.parse_args()
    private=Path(os.environ.get('EMR_PRIVATE_ROOT',str(Path(os.environ['LOCALAPPDATA'])/'EMR_Paper1_Reproduction'))).resolve()
    original=private/'AES192_MATCHED_01';out=private/'AES192_S4_MATCHED_01'
    plan=read_json(original/'RUN_PLAN.json');check(plan==read_json(PLAN),'Source plan changed')
    cfg=read_json(ROOT/'settings.json');check(cfg['rpc_url']==plan['rpc_url'] and cfg['epsilons']==plan['epsilons'],'Configuration drift')
    data=matches(plan);pid,block=verify_chain(plan)
    check(len(list(original.rglob('COMPLETE.json')))==405,'S1-S3 not complete')
    jobs=[(n,t) for n in [10,100,250] for t in range(1,6)]
    check(shutil.disk_usage(private).free>500*1024*1024,'Insufficient private local disk space')
    def common(n,t):
        return [sys.executable,'-B',str(ROOT/'scripts'/'run_record_perturbation.py'),'--category','personal','--records',str(n),'--trial',str(t),'--ganache-pid',str(pid),'--pause-ms','100','--source-root',str(original/'S2'),'--results-root',str(out/'S4'),'--csv',str(data['personal',n])]
    for n,t in jobs:
        src=source_path(original,'S2','personal',n,t)
        check(verified(src,'S2','personal',n,t,plan),'Source S2 verification failed')
        r=subprocess.run(common(n,t)+['--check-only'],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
        check(r.returncode==0 and 'CHECK PASSED' in r.stdout,f'Preflight failed for Personal {n} trial {t}; exit {r.returncode}')
    check(verify_chain(plan,pid)[1]==block,'Chain changed during preflight')
    print('Preflight PASS: 15/15 original S2 contracts, keys and local data verified; no writes.',flush=True)
    if not args.execute:return
    out.mkdir(parents=True,exist_ok=True);logs=out/'logs_resume_02';logs.mkdir(exist_ok=False)
    if not (out/'RUN_PLAN.json').exists():
        (out/'RUN_PLAN.json').write_text(json.dumps({'source':'AES192_MATCHED_01','sizes':[10,100,250],'trials':5,'epsilons':plan['epsilons'],'pause_ms':100,'sensitivity':10,'expected_cases':105,'expected_reads':12600,'start_block':block},indent=2),encoding='utf-8')
    else:
        check(read_json(out/'RUN_PLAN.json')['start_block']==block,'S4 chain changed since initial run')
    for i,(n,t) in enumerate(jobs,1):
        check(verify_chain(plan,pid)[1]==block,'Chain changed; do not continue')
        existing=list((out/'S4'/'personal'/str(n)/f'trial_{t:02d}').rglob('COMPLETE.json'))
        if len(existing)==7:
            print(f'[{i}/15] SKIP 7 saved cases',flush=True)
            continue
        print(f'[{i}/15] Start S4 personal {n} trial {t}',flush=True)
        with (logs/f'batch_{i:02d}.log').open('x',encoding='utf-8') as f:
            r=subprocess.run(common(n,t),cwd=ROOT,stdout=f,stderr=subprocess.STDOUT)
        check(r.returncode==0,f'S4 batch {i} failed, exit code {r.returncode}')
        found=list((out/'S4'/'personal'/str(n)/f'trial_{t:02d}').rglob('COMPLETE.json'))
        check(len(found)==7,f'S4 batch {i} incomplete')
        print(f'[{i}/15] PASS',flush=True)
    check(verify_chain(plan,pid)[1]==block,'Unexpected blockchain write')
    check(len(list((out/'S4').rglob('COMPLETE.json')))==105,'Unexpected S4 count')
    combo=out/'combined';check(not combo.exists(),'Combined output already exists')
    with (logs/'collection.log').open('x',encoding='utf-8') as f:
        r=subprocess.run([sys.executable,'-B',str(ROOT/'scripts'/'collect_record_perturbation.py'),'--input',str(out/'S4'),'--source-root',str(original/'S2'),'--output',str(combo)],cwd=ROOT,stdout=f,stderr=subprocess.STDOUT)
    check(r.returncode==0,'S4 collection validation failed')
    counts={}
    for f in ['case_summary.csv','attribute_summary.csv','performance_five_run_summary.csv','attribute_five_run_summary.csv']:
        with (combo/f).open(encoding='utf-8-sig',newline='') as h: counts[f]=sum(1 for _ in csv.DictReader(h))
    check(counts=={'case_summary.csv':105,'attribute_summary.csv':420,'performance_five_run_summary.csv':462,'attribute_five_run_summary.csv':672},'S4 summary coverage mismatch')
    print('COMPLETE: S4 105 cases, 12600 verified reads, zero writes; 420 attribute trials, 462 performance groups, 672 attribute groups.',flush=True)
if __name__=='__main__':
    main()