"""Phase 5: aggregate only the verified AES-only benchmark, no old results comparison."""
import argparse,csv,json,math,statistics as st,collections,sys
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from scipy.stats import t as student_t
from run_phase4_matched import case_path,verified,read_json,ALGORITHMS
from analyze import METRICS
from run_csv_case import NEW_METRICS
from run_live_privacy import LIVE_METRICS

CATS=['personal','treatment','history']; SIZES=[10,100,250]; TRIALS=list(range(1,6))
ALGO=dict(ALGORITHMS)
BASE=list(dict.fromkeys(METRICS+NEW_METRICS+['deployment_ms','deployment_gas','gas_insert_total','original_total_bytes','calldata_total_bytes','prepare_total_ms','json_display_total_ms','query_total_ms','anon_json_display_ms','dp_json_display_ms','insert_successes','fetch_successes','stage_wall_ms']))
LIVE=list(dict.fromkeys(LIVE_METRICS))
def read_rows(p):
    with p.open(encoding='utf-8-sig',newline='') as f: return list(csv.DictReader(f))
def write_csv(p,heads,rows):
    with p.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f);w.writerow(heads);w.writerows(rows)
def need(c,reason):
    if not c: raise RuntimeError(reason)
def num(x):
    if x is None or x=='': return None
    v=float(x);need(math.isfinite(v),'Nonfinite recorded measurement');return v
def unit(m):
    if m.endswith('_ms'):return 'ms'
    if m.endswith('_pct') or m.endswith('_pct_host_capacity'):return '%'
    if m.endswith('_bytes'):return 'bytes'
    if m.endswith('_mib'):return 'MiB'
    if m.endswith('_mb_end'):return 'MB (source label)'
    if m.endswith('_mib_per_sec'):return 'MiB/s'
    if m.endswith('_records_per_sec'):return 'records/s'
    if 'gas' in m:return 'gas units'
    if m in ('privacy_sq_error','privacy_theoretical_variance'):return 'count squared'
    if m.startswith('privacy_') or m=='laplace_scale':return 'count units'
    return 'count'
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--input',type=Path,required=True);ap.add_argument('--output',type=Path,required=True);a=ap.parse_args()
    inp=a.input.resolve();out=a.output.resolve()
    need(out.is_relative_to(inp.parent) and out!=inp and not out.is_relative_to(inp),'Output must be private, separate from raw run')
    plan=read_json(inp/'RUN_PLAN.json');eps=plan['epsilons'];need(eps==[0.05,0.1,0.4,0.5,0.7,1.0,2.0],'Unexpected epsilon set')
    expected={};groups=collections.defaultdict(dict);case_counts=collections.Counter();record_counts=collections.Counter();fields=collections.defaultdict(set)
    for stage in ['S1','S2','S3']:
        for c in CATS:
            for n in SIZES:
                for trial in TRIALS:
                    for e in (eps if stage=='S3' else [None]):
                        p=case_path(inp,stage,c,n,trial,e)
                        need(verified(p,stage,c,n,trial,plan,e),'Case verification failed')
                        r,=read_rows(p/'case_summary.csv')
                        key=(stage,c,n,e);need(trial not in groups[key],'Duplicate case')
                        need(r['scenario']=={'S1':'S1_PLAINTEXT','S2':'S2_ENCRYPTED','S3':'S3_LIVE_PRIVACY'}[stage],'Incorrect scenario')
                        need(int(r['fetch_successes'])==n,'Fetch count mismatch')
                        if stage != 'S3':need(int(r['insert_successes'])==n and abs(float(r['pause_seconds'])-.1)<1e-9,'Insert count or pause mismatch')
                        else:need(int(r['pause_ms'])==100 and int(r['new_insert_transactions'])==0,'Invalid S3 pause or insert count')
                        # Per-record validation remains local; never emit or recopy row details.
                        rr=read_rows(p/'per_record.csv')
                        need(len(rr)==n and all(x['verify_ok'].lower()=='true' for x in rr),'Per-record verification failed')
                        need(sorted(int(x['record_index']) for x in rr)==list(range(n)),'Record index mismatch')
                        del rr
                        case_counts[stage]+=1;record_counts[stage]+=n
                        ms=LIVE if stage=='S3' else BASE
                        m={k:num(r.get(k)) for k in ms}
                        groups[key][trial]=m;fields[stage].update(k for k,v in m.items() if v is not None)
    need(dict(case_counts)=={'S1':45,'S2':45,'S3':315},'Unexpected scenario counts')
    need(dict(record_counts)=={'S1':5400,'S2':5400,'S3':37800},'Unexpected validated row counts')
    need(len(list(inp.rglob('COMPLETE.json')))==405,'Unexpected marker number')
    headers=['Scenario','Category','Algorithm','Records','Epsilon','Metric','Unit','Trial 1','Trial 2','Trial 3','Trial 4','Trial 5','Trials','Mean','Sample SD','95% CI low','95% CI high','Status']
    summary=[]; lookup={}; raw=[]
    raw_heads=['Scenario','Category','Algorithm','Records','Epsilon','Trial']+list(dict.fromkeys(BASE+LIVE))
    for (stage,c,n,e),trials in groups.items():
        need(sorted(trials)==TRIALS,'Incomplete group')
        algo='NONE' if stage=='S1' else ALGO[c]
        for tr,m in sorted(trials.items()):raw.append([stage,c,algo,n,e,tr]+[m.get(k) for k in raw_heads[6:]])
        for metric in (LIVE if stage=='S3' else BASE):
            vals=[trials[i].get(metric) for i in TRIALS]
            if all(v is None for v in vals):continue
            valid=[v for v in vals if v is not None]; cnt=len(valid)
            mean=st.mean(valid);sd=st.stdev(valid) if cnt>1 else None
            half=float(student_t.ppf(.975,cnt-1))*sd/math.sqrt(cnt) if cnt>1 else None
            row=[stage,c,algo,n,e,metric,unit(metric),*vals,cnt,mean,sd,mean-half if half is not None else None,mean+half if half is not None else None,'COMPLETE' if cnt==5 else 'PARTIAL']
            summary.append(row);lookup[stage,c,n,e,metric]=(mean,sd,cnt)
    priv_headers=['Category','Algorithm','Records','Epsilon','Trials','Sensitivity','Laplace scale','Mean noise','MAE','MSE','RMSE','Empirical sample variance','Theoretical variance','Mean relative error (%)']
    privacy=[]
    for (stage,c,n,e),trials in groups.items():
        if stage!='S3':continue
        ns=[trials[i]['privacy_noise'] for i in TRIALS]
        aerr=[trials[i]['privacy_abs_error'] for i in TRIALS];sq=[trials[i]['privacy_sq_error'] for i in TRIALS]
        need(all(math.isclose(abs(x),y,rel_tol=1e-8,abs_tol=1e-8) for x,y in zip(ns,aerr)),'DP absolute error mismatch')
        need(all(math.isclose(x*x,y,rel_tol=1e-8,abs_tol=1e-8) for x,y in zip(ns,sq)),'DP squared error mismatch')
        sens=trials[1]['privacy_sensitivity'];scale=trials[1]['laplace_scale'];tv=trials[1]['privacy_theoretical_variance']
        need(math.isclose(scale,sens/e,rel_tol=1e-8) and math.isclose(tv,2*scale**2,rel_tol=1e-8),'DP theoretical parameter mismatch')
        rel=[trials[i]['privacy_relative_error_pct'] for i in TRIALS if trials[i]['privacy_relative_error_pct'] is not None]
        privacy.append([c,ALGO[c],n,e,5,sens,scale,st.mean(ns),st.mean(aerr),st.mean(sq),math.sqrt(st.mean(sq)),st.variance(ns),tv,st.mean(rel) if rel else None])
    need(len(privacy)==63 and len(raw)==405,'Output coverage mismatch')
    # Preserve explicit missing measurements; never substitute S2 for a fresh S3 read.
    cover=[['S1 plaintext',45,case_counts['S1'],5400,record_counts['S1'],'PASS'],['S2 encrypted',45,case_counts['S2'],5400,record_counts['S2'],'PASS'],['S3 live aggregate DP',315,case_counts['S3'],37800,record_counts['S3'],'PASS']]
    cover_head=['Scenario','Expected cases','Verified cases','Expected reads','Verified reads','Status']
    out.mkdir(parents=True,exist_ok=True);chart=out/'charts';chart.mkdir(exist_ok=True)
    write_csv(out/'case_metrics.csv',raw_heads,raw)
    write_csv(out/'metric_summary.csv',headers,summary)
    write_csv(out/'privacy_utility_summary.csv',priv_headers,privacy)
    write_csv(out/'coverage.csv',cover_head,cover)
    # Figures use exactly the summary values. Do not compare historical DES data.
    labels={'personal':'Personal (AES-256-GCM)','treatment':'Treatment (AES-192-GCM)','history':'Past History (AES-128-GCM)'}
    def line_plot(metric,stages,live=False):
        fig,axes=plt.subplots(1,3,figsize=(13,4.3),sharey=False)
        for c,ax in zip(CATS,axes):
            if live:
                for n,color in zip(SIZES,['#176B87','#C36D22','#7362A2']):
                    xx=[e for e in eps if ('S3',c,n,e,metric) in lookup]
                    yy=[lookup['S3',c,n,e,metric][0] for e in xx]
                    if xx:ax.plot(xx,yy,marker='o',label=f'n={n}',color=color)
                ax.set_xscale('log');ax.set_xticks(eps,labels=[f'{e:g}' for e in eps]);ax.tick_params(axis='x',labelrotation=40);ax.set_xlabel('Epsilon')
            else:
                for s,color in zip(stages,['#176B87','#C36D22']):
                    xx=[n for n in SIZES if (s,c,n,None,metric) in lookup]
                    if xx:
                        vv=[lookup[s,c,n,None,metric] for n in xx];ax.errorbar(xx,[v[0] for v in vv],yerr=[v[1] or 0 for v in vv],marker='o',capsize=3,label=s,color=color)
                ax.set_xticks(SIZES);ax.set_xlabel('Records')
            ax.set_title(labels[c],fontsize=10);ax.set_ylabel(unit(metric));ax.grid(axis='y',alpha=.2)
            if ax.lines:ax.legend(fontsize=8)
        fig.suptitle(metric.replace('_',' ').title()+(' (S3 Live DP)' if live else ' (S1 / S2)'))
        fig.tight_layout();name=('S3_' if live else 'S1_S2_')+metric+'.png';fig.savefig(chart/name,dpi=160);plt.close(fig)
    for m in ['total_insert_e2e_ms','total_retrieve_display_ms','gas_insert_mean','gas_insert_total','deployment_gas','deployment_ms','stored_total_bytes','ciphertext_expansion_pct','insert_records_per_sec','fetch_records_per_sec','insert_sustained_records_per_sec','fetch_sustained_records_per_sec','encryption_total_ms','decryption_total_ms','encryption_mib_per_sec','decryption_mib_per_sec','rpc_latency_mean_ms','python_sampled_peak_rss_mib','python_cpu_pct_host_capacity','ganache_sampled_peak_rss_mib','ganache_cpu_pct_host_capacity','rpc_request_body_bytes','rpc_response_body_bytes','insert_success_pct','fetch_verification_pct','crypto_roundtrip_pct']:
        if any(k[4]==m and k[0] in ('S1','S2') for k in lookup):line_plot(m,['S1','S2'])
    for m in ['total_anon_retrieve_display_ms','total_dp_retrieve_display_ms','fetch_rpc_total_ms','decryption_total_ms','anon_total_ms','dp_total_ms','fetch_records_per_sec','fetch_sustained_records_per_sec','python_cpu_pct_host_capacity','python_sampled_peak_rss_mib','ganache_cpu_pct_host_capacity','ganache_sampled_peak_rss_mib','anon_suppression_pct','anon_generalized_pct','anon_presence_recoded_pct','anon_direct_retention_pct','privacy_abs_error','privacy_sq_error','privacy_relative_error_pct','laplace_scale','fetch_verification_pct','new_insert_transactions']:
        if any(k[4]==m and k[0]=='S3' for k in lookup):line_plot(m,['S3'],True)
    for metric,index in [('RMSE',10),('MAE',8),('MSE',9),('Empirical variance',11)]:
        fig,axes=plt.subplots(1,3,figsize=(13,4.3))
        for c,ax in zip(CATS,axes):
            for n,color in zip(SIZES,['#176B87','#C36D22','#7362A2']):
                rows=[r for r in privacy if r[0]==c and r[2]==n];ax.plot([r[3] for r in rows],[r[index] for r in rows],marker='o',color=color,label=f'n={n}')
            if index==11:ax.plot([r[3] for r in rows],[r[12] for r in rows],color='#333333',linestyle='--',label='Theoretical variance')
            ax.set_xscale('log');ax.set_xticks(eps,labels=[f'{e:g}' for e in eps]);ax.tick_params(axis='x',labelrotation=40);ax.set_xlabel('Epsilon');ax.set_title(labels[c],fontsize=10);ax.grid(axis='y',alpha=.2);ax.legend(fontsize=8)
        fig.suptitle('Aggregate DP: '+metric);fig.tight_layout();fig.savefig(chart/('DP_'+metric.replace(' ','_')+'.png'),dpi=160);plt.close(fig)
    overview=[['AES-only EMR benchmark','23 Dec 2026'],['Configuration','Personal AES-256-GCM; Treatment AES-192-GCM; Past History AES-128-GCM'],['Cases','405 (45 S1; 45 S2; 315 S3)'],['Dataset sizes','10, 100, 250'],['Independent trial count',5],['Epsilon','0.05, 0.1, 0.4, 0.5, 0.7, 1, 2'],['Programmed pause','100 ms; active times exclude pauses; sustained throughput includes pauses'],['S3 interpretation','Fresh verified reads of the corresponding S2 encrypted contract; no additional writes or gas'],['Statistics','Mean, sample SD and two-sided Student t 95% CI; five independent trials per group'],['Missing values','Blank = not measured / not applicable; never substituted with zero'],['DP variance','Five trials per group; empirical variance is noisy'],['Scope','No old DES comparison; separate attribute-level DP / RTPBA experiments not rerun'],['Handling','Private local evaluation only; exact and noisy query counts are not cleared for external sharing.']]
    sheets={'Overview':[['Item','Details']]+overview,'Coverage':[cover_head]+cover,'Metric Summary':[headers]+summary,'DP Utility':[priv_headers]+privacy,'Case Metrics':[raw_heads]+raw}
    (out/'workbook_data.json').write_text(json.dumps(sheets,allow_nan=False),encoding='utf-8')
    audit={'cases':dict(case_counts),'verified_fetches':dict(record_counts),'groups':len(groups),'metric_rows':len(summary),'privacy_groups':len(privacy),'unique_metrics':{s:len(v) for s,v in fields.items()},'partial_metric_groups':sum(r[-1]=='PARTIAL' for r in summary),'charts':len(list(chart.glob('*.png'))),'old_results_used':False}
    (out/'phase5_audit.json').write_text(json.dumps(audit,indent=2),encoding='utf-8')
    print(json.dumps(audit))
if __name__=='__main__':
    main()
