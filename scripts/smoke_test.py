"""Integration smoke: temporary copy, fictional CSVs, fresh in-memory Ganache, no patient data."""
import argparse, subprocess,sys,os,json,csv,shutil,socket,tempfile,time
from pathlib import Path
from web3 import Web3
ROOT=Path(__file__).resolve().parents[1]
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--ganache-module',type=Path,required=True,help='Path to the installed ganache npm module (e.g. node_modules/ganache)')
    ap.add_argument('--node',default='node')
    ap.add_argument('--workdir',type=Path,required=True,help='New directory outside repository')
    a=ap.parse_args();base=a.workdir.resolve()
    if base.exists() or base.is_relative_to(ROOT):ap.error('Choose new test directory outside repository')
    base.mkdir(parents=True); cloned=base/'code';shutil.copytree(ROOT,cloned)
    env=os.environ.copy();env['LOCALAPPDATA']=str(base/'localappdata')
    env['PYTHONDONTWRITEBYTECODE']='1'
    Path(env['LOCALAPPDATA']).mkdir()
    def command(script,*args,stdin=None):
        r=subprocess.run([sys.executable,'-B',str(cloned/'scripts'/script),*map(str,args)],cwd=cloned,env=env,input=stdin,text=True,capture_output=True,timeout=180)
        if r.returncode:
            (base/'test_error.log').write_text(r.stdout+'\n'+r.stderr,encoding='utf-8')
            raise RuntimeError(f'{script} failed; inspect local synthetic log')
        return r.stdout
    command('self_test.py')
    command('generate_synthetic_inputs.py','--output',base/'inputs')
    # Use isolated available port, not the user's actual chain.
    with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    cfg=json.loads((cloned/'settings.json').read_text());cfg['rpc_url']=f'http://127.0.0.1:{port}'
    (cloned/'settings.json').write_text(json.dumps(cfg))
    nodejs=base/'test_ganache.cjs'
    nodejs.write_text("const g=require(process.argv[2]); const s=g.server({logging:{quiet:true},chain:{chainId:1337,hardfork:'shanghai'},wallet:{totalAccounts:3,defaultBalance:1000},miner:{blockGasLimit:30000000}}); s.listen(Number(process.argv[3]),'127.0.0.1').catch(e=>{process.exit(1)});")
    proc=subprocess.Popen([a.node,str(nodejs),str(a.ganache_module.resolve()),str(port)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    try:
        w=Web3(Web3.HTTPProvider(cfg['rpc_url'],request_kwargs={'timeout':3}))
        for _ in range(60):
            if proc.poll() is not None:raise RuntimeError('Ganache startup failed')
            if w.is_connected():break
            time.sleep(.25)
        else:raise RuntimeError('Ganache startup timeout')
        from csv_inputs import FILES
        results=base/'runs';counts={}
        def verify(path,kind,n=10):
            with (path/'case_summary.csv').open(encoding='utf-8',newline='') as f: r,=list(csv.DictReader(f))
            assert (path/'COMPLETE.json').is_file() and r['verification_passed'].lower()=='true' and int(r['fetch_successes'])==n
            if kind in ('S3','S4'):
                assert r['start_block']==r['end_block'] and int(r['new_insert_transactions'])==0
            else:assert int(r['insert_successes'])==n
            counts[kind]=counts.get(kind,0)+1
        for c in ['personal','treatment','history']:
            common=['--category',c,'--records','10','--trial','1','--csv',base/'inputs'/FILES[c][10],'--ganache-pid',str(proc.pid),'--pause-ms','100']
            for kind,scenario in [('S1','plaintext'),('S2','encrypted')]:
                command('run_csv_case.py',*common,'--scenario',scenario,'--results-root',results/kind,'--enable-transactions',*(['--retain-live-key'] if kind=='S2' else []),stdin='NEW GANACHE WORKSPACE\n')
                verify(results/kind/c/'10'/'trial_01'/scenario,kind)
            command('run_live_privacy.py',*common,'--source-root',results/'S2','--results-root',results/'S3','--epsilon','0.5')
            verify(results/'S3'/c/'10'/'trial_01'/'privacy_live'/'eps_0.5','S3')
            if c=='personal':
                command('run_record_perturbation.py',*common,'--source-root',results/'S2','--results-root',results/'S4','--epsilon','0.5')
                verify(results/'S4'/c/'10'/'trial_01'/'record_perturbation'/'eps_0.5','S4')
        assert counts=={'S1':3,'S2':3,'S3':3,'S4':1},counts
        print(json.dumps({'synthetic_only':True,'verified_cases':counts,'writes':60,'reads':100,'read_only_S3_S4':True,'crypto_self_test':'pass'}))
    finally:
        if proc.poll() is None:proc.terminate();proc.wait(timeout=15)
if __name__=='__main__':main()
