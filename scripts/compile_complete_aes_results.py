"""Compile S1-S4 AES-only results, using only new measurements.
Patient-level numeric pairing is processed locally and reduced to private trial/group statistics.
No old experimental measurement is used. Keep output in non-synced local storage.
"""
import argparse,csv,json,math,statistics as st,collections,zipfile,re,sys,shutil,hashlib
from pathlib import Path
from xml.etree import ElementTree as ET
from scipy.stats import t as tdist
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from run_phase4_matched import ROOT
CATS=['personal','treatment','history']; ALGO={'personal':'AES-256-GCM','treatment':'AES-192-GCM','history':'AES-128-GCM'}
NS=[10,100,250];EPS=[.05,.1,.4,.5,.7,1.,2.];T=[1,2,3,4,5]
ATTRS=['age','admissionheight','admissionweight','dischargeweight'];UNITS=['years','cm','kg','kg']
def need(x,msg):
    if not x:raise RuntimeError(msg)
def read(p):
    with p.open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
def f(x):
    if x in ('',None):return None
    v=float(x);need(math.isfinite(v),'Nonfinite numeric measurement');return v
def mean(v):
    a=[x for x in v if x is not None]
    return st.mean(a) if a else None
def sd(v):
    a=[x for x in v if x is not None]
    return st.stdev(a) if len(a)>1 else None
def ratio(x,y,k=1):
    return x/y*k if x is not None and y is not None and y>0 else None
def add(*v):return sum(v) if all(x is not None for x in v) else None
def summary(v):
    vals=[x for x in v if x is not None]; k=len(vals)
    if not k:return [0,None,None,None,None,None,None,None]
    a=st.mean(vals);s=sd(vals); ci=float(tdist.ppf(.975,k-1))*s/math.sqrt(k) if k>1 else None
    return [k,a,s,st.median(vals),min(vals),max(vals),a-ci if ci is not None else None,a+ci if ci is not None else None]
SUMMARY=['Trials','Mean','Sample SD','Median','Minimum','Maximum','95% CI low','95% CI high']
def write(p,rows):
    with p.open('w',newline='',encoding='utf-8-sig') as h:csv.writer(h).writerows(rows)
def col(n):
    return chr(65+n) if n<26 else 'A'+chr(65+n-26)
def paired(path,n):
    # Open only numeric columns M:AB of the known private workbook, never copy rows or identifiers to any output.
    with zipfile.ZipFile(path) as z:
        wb=ET.fromstring(z.read('xl/workbook.xml'))
        sheets=[x.get('name') for x in wb.iter() if x.tag.endswith('}sheet')]
        need(sheets==['Performance Metrics','Patient Records','Attribute Statistics'],'Private workbook sheet order differs')
        tree=ET.fromstring(z.read('xl/worksheets/sheet2.xml'))
        pairs=[[] for _ in ATTRS]; count=0
        for row in (x for x in tree.iter() if x.tag.endswith('}row')):
            i=int(row.attrib['r'])
            if i==1:continue
            count+=1
            cells={}
            for cell in row:
                if not cell.tag.endswith('}c'):continue
                addr=cell.get('r','');letter=re.sub(r'\d+$','',addr)
                if letter not in {col(12+4*k+j) for k in range(4) for j in (0,1)}:continue
                val=next((q.text for q in cell if q.tag.endswith('}v')),None)
                if val is not None: cells[letter]=f(val)
            for k in range(4):
                x=cells.get(col(12+4*k));y=cells.get(col(13+4*k))
                need((x is None)==(y is None),'Pair missing on one side')
                if x is not None:pairs[k].append((x,y))
        need(count==n,'S4 private workbook record count mismatch')
        return pairs
def augment(r,stage):
    g=lambda k:f(r.get(k));n=int(r['Records'] if stage!='S4' else r['records']);orig=g('original_total_bytes')
    a={}
    a['active_fetch_ms']=ratio(n*1000,g('fetch_records_per_sec'))
    a['decrypt_mib_per_sec_derived']=ratio(orig,g('decryption_total_ms'),1000/1048576)
    a['rpc_total_body_bytes']=add(g('rpc_request_body_bytes'),g('rpc_response_body_bytes'))
    a['rpc_total_kib_per_record']=ratio(a['rpc_total_body_bytes'],n,1/1024)
    for out,src in [('insert','total_insert_e2e_ms'),('retrieve','total_retrieve_display_ms'),('fetch_rpc','fetch_rpc_total_ms'),('encrypt','encryption_total_ms'),('decrypt','decryption_total_ms')]:
        a[out+'_ms_per_record']=ratio(g(src),n)
        if out!='fetch_rpc':a[out+'_ms_per_orig_kib']=ratio(g(src),orig,1024)
    a['encryption_share_pct']=ratio(g('encryption_total_ms'),g('total_insert_e2e_ms'),100)
    a['decryption_share_pct']=ratio(g('decryption_total_ms'),g('total_retrieve_display_ms') if stage!='S3' else a['active_fetch_ms'],100)
    a['gas_per_record']=ratio(g('gas_insert_total'),n)
    a['gas_per_orig_kib']=ratio(g('gas_insert_total'),orig,1024)
    for x in ['original','stored','calldata']:a[x+'_bytes_per_record']=ratio(g(x+'_total_bytes'),n)
    a['privacy_stage_share_pct']=ratio(g('privacy_stage_wall_ms'),g('stage_wall_ms'),100)
    # Branch elapsed times in live S3 are the recorded active fetch + branch-specific processing.
    for branch in ['anon','dp']:
        branch_ms=g('total_'+branch+'_retrieve_display_ms')
        processing=add(g('anon_total_ms'),g('anon_json_display_ms')) if branch=='anon' else add(g('query_total_ms'),g('dp_total_ms'),g('dp_json_display_ms'))
        a[branch+'_branch_ms']=branch_ms
        a[branch+'_branch_records_per_sec']=ratio(n*1000,branch_ms)
        a[branch+'_processing_share_pct']=ratio(processing,branch_ms,100)
    if stage=='S4':
        a['perturbation_records_per_sec']=ratio(n*1000,g('perturbation_ms'))
        a['perturbation_share_pct']=ratio(g('perturbation_ms'),g('active_retrieval_and_perturbation_ms'),100)
    return a
def grouped_table(groups,heads):
    result=[heads+['Metric','Trial 1','Trial 2','Trial 3','Trial 4','Trial 5']+SUMMARY]
    for key,values in groups.items():
        need(sorted(values)==T,'Missing trial in summary')
        metrics=sorted(set().union(*(v.keys() for v in values.values())))
        for m in metrics:
            v=[values[t].get(m) for t in T]
            if all(x is None for x in v):continue
            result.append(list(key)+[m]+v+summary(v))
    return result
def metric_sheets(sheets,new_name,groups,heads):
    sheets[new_name]=grouped_table(groups,heads)
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--private-root',type=Path,required=True);ap.add_argument('--out',type=Path,required=True);a=ap.parse_args()
    root=a.private_root.resolve();out=a.out.resolve();need(out.is_relative_to(root) and not out.exists(),'Output must be a new private folder')
    src=root/'PHASE5_AES192_RESULTS';s4=root/'AES192_S4_MATCHED_01';oldchain=root/'AES192_MATCHED_01'
    need(any('COMPLETE: S4 105 cases' in log.read_text(encoding='utf-8') for log in [s4/'driver_stdout.log',s4/'driver_resume_02_stdout.log'] if log.exists()),'S4 not complete')
    need(len(list((s4/'S4').rglob('COMPLETE.json')))==105,'S4 marker count mismatch')
    s4case=read(s4/'combined'/'case_summary.csv');s4attrs=read(s4/'combined'/'attribute_summary.csv')
    need(len(s4case)==105 and len(s4attrs)==420,'S4 combined counts')
    sheets=json.loads((src/'workbook_data.json').read_text(encoding='utf-8'))
    sheets['Overview'][1]=['Complete AES-only S1-S4 benchmark','23-24 Dec 2026']
    for row in sheets['Overview']:
        if row[0]=='Cases':row[1]='510 (45 S1; 45 S2; 315 S3; 105 S4)'
        if row[0]=='Scope':row[1]='No old DES comparison; standalone policy and RTPBA experiments not rerun'
    sheets['Overview'].append(['S4','105 cases, 12,600 additional verified live reads, zero additional writes. Personal AES-256-GCM; assumed sensitivity 10.'])
    sheets['Overview'].append(['Scope of full benchmark','510 cases, 10,800 writes, 61,200 verified reads. Separate offline privacy/RTPBA studies are historical unchanged mechanisms.'])
    sheets['Coverage'].append(['S4 live record-level DP',105,105,12600,12600,'PASS'])
    rows=[dict(zip(sheets['Case Metrics'][0],v)) for v in sheets['Case Metrics'][1:]]
    need(len(rows)==405,'Wrong S1-S3 case count')
    # All original direct S1–S3 metrics + derived metrics, close coverage gaps for earlier presentation tables.
    comp=collections.defaultdict(dict); rawcomp=[]; agg=collections.defaultdict(dict);attrgroups=collections.defaultdict(dict);s4perf=collections.defaultdict(dict)
    algo={'S1':'NONE','S2':'AES','S3':'AES','S4':'AES-256-GCM'}
    for r in rows:
        stage=r['Scenario'];c=r['Category'];n=int(r['Records']);e=f(r['Epsilon']);trial=int(r['Trial'])
        base={k:f(v) for k,v in r.items() if k not in ['Scenario','Category','Algorithm','Records','Epsilon','Trial']}
        base.update(augment(r,stage));comp[(stage,c,ALGO[c] if stage!='S1' else 'NONE',n,e)][trial]=base
        rawcomp.append((stage,c,r['Algorithm'],n,e,trial,base))
        if stage=='S3':
            q=base['privacy_true_count'];y=base['privacy_noisy_count'];noise=base['privacy_noise'];b=base['laplace_scale']
            ss=read(oldchain/'S2'/c/str(n)/f'trial_{trial:02d}'/'encrypted'/'case_summary.csv')[0];cohort=int(ss['unique_stays'])
            need(math.isclose(y-q,noise,rel_tol=1e-8,abs_tol=1e-8),'Aggregate noise mismatch')
            aa={'true_count':q,'unique_icu_stays':cohort,'noisy_count':y,'mean_noise':noise,'mae':abs(noise),'mse':noise**2,'rmse':abs(noise),'relative_error_pct':ratio(abs(noise),q,100),'laplace_scale':b,'expected_mae':b,'expected_mse':2*b*b,'expected_rmse':math.sqrt(2)*b,'expected_relative_error_pct':ratio(b,q,100),'theoretical_95pct_absolute_noise_radius':b*math.log(20),'negative_trial':int(y<0),'above_observed_cohort_trial':int(y>cohort)}
            for k in (1,2,5):aa[f'within_{k}_counts_pct']=100*int(abs(noise)<=k);aa[f'expected_within_{k}_counts_pct']=100*(-math.expm1(-k/b))
            agg[(c,n,e)][trial]=aa
    # S4 aggregate outputs have no identifiable data; read numerical pair columns locally to recover exact prior tolerance/MAPE metrics.
    expectedattrs={(int(r['records']),int(r['trial']),float(r['epsilon']),r['attribute']):r for r in s4attrs}
    pool=collections.defaultdict(lambda:{'x':[],'y':[],'noise':[]})
    for r in sorted(s4case,key=lambda z:(int(z['records']),int(z['trial']),float(z['epsilon']))):
        n=int(r['records']);t=int(r['trial']);e=float(r['epsilon']);b=f(r['laplace_scale']);need(r['verification_passed'].lower()=='true' and r['start_block']==r['end_block'] and int(r['new_insert_transactions'])==0,'S4 case failed')
        ignored={'protocol_version','run_id','utc_timestamp','category','records','trial','epsilon','dataset_sha256','source_run_id','contract_address','chain_id','genesis_hash','start_block','end_block','ganache_pid','verification_passed'}
        base={k:f(v) for k,v in r.items() if k not in ignored};base.update(augment(r,'S4'))
        comp[('S4','personal',ALGO['personal'],n,e)][t]=base
        s4perf[(n,e)][t]=base
        rawcomp.append(('S4','personal',ALGO['personal'],n,e,t,base))
        d=s4/'S4'/'personal'/str(n)/f'trial_{t:02d}'/'record_perturbation'/f'eps_{e:g}'
        book=d/'PRIVATE_Patient_Details_Export.xlsx';marker=json.loads((d/'COMPLETE.json').read_text())
        need(hashlib.sha256(book.read_bytes()).hexdigest()==marker['excel_sha256'],'S4 private Excel hash mismatch')
        pairs=paired(book,n)
        for attr,unit,xy in zip(ATTRS,UNITS,pairs):
            observed=expectedattrs[n,t,e,attr];x=[p[0] for p in xy];y=[p[1] for p in xy];noise=[v-u for u,v in xy];ae=[abs(z) for z in noise];k=len(x)
            need(int(observed['valid_count'])==k and int(observed['missing_count'])==n-k,'S4 valid row count mismatch')
            mse=mean([z*z for z in noise]);need(mse is None or math.isclose(mse,f(observed['mse']),rel_tol=1e-8,abs_tol=1e-8),'S4 MSE mismatch')
            if k:need(math.isclose(mean(ae),f(observed['mae']),rel_tol=1e-8,abs_tol=1e-8),'S4 MAE mismatch')
            pos=[(u,z) for u,z in zip(x,ae) if u>0]
            v={'valid_count':k,'missing_count':n-k,'positive_denominator_count':len(pos),'mean_noise':mean(noise),'sample_noise_variance':st.variance(noise) if k>1 else None,'mse':mse,'mae':mean(ae),'rmse':math.sqrt(mse) if mse is not None else None,'theoretical_variance':2*b*b,'laplace_scale':b,'expected_mae':b,'expected_mse':2*b*b,'expected_rmse':math.sqrt(2)*b,'mape_pct':mean([100*z/abs(u) for u,z in pos]),'expected_mape_pct':mean([100*b/abs(u) for u,z in pos]),'original_mean':mean(x),'perturbed_mean':mean(y),'negative_outputs':sum(v<0 for v in y),'nonpositive_outputs':sum(v<=0 for v in y),'original_nonpositive':sum(v<=0 for v in x),'positive_to_nonpositive':sum(u>0 and v<=0 for u,v in xy),'nonpositive_pct':ratio(sum(v<=0 for v in y),k,100),'theoretical_95pct_absolute_noise_radius':b*math.log(20)}
            for tol in (1,2,5,10):
                v[f'within_{tol}_pct']=ratio(sum(z<=tol for z in ae),k,100)
                v[f'expected_within_{tol}_pct']=100*(-math.expm1(-tol/b))
            attrgroups[(n,e,attr,unit)][t]=v
            pp=pool[n,e,attr];pp['x'].extend(x);pp['y'].extend(y);pp['noise'].extend(noise)
        del pairs
    need(len(rawcomp)==510 and len(agg)==63 and len(attrgroups)==84 and len(s4perf)==21,'Complete compilation coverage mismatch')
    # Add all original measured values and derived five-trial distributions, leaving gaps blank.
    allfields=sorted(set().union(*(r[-1].keys() for r in rawcomp)))
    sheets['Complete Case Metrics']=[['Scenario','Category','Algorithm','Records','Epsilon','Trial']+allfields]+[list(z[:-1])+[z[-1].get(m) for m in allfields] for z in rawcomp]
    sheets['Complete Metric Summary']=grouped_table(comp,['Scenario','Category','Algorithm','Records','Epsilon'])
    sheets['S4 Performance']=grouped_table(s4perf,['Records','Epsilon'])
    sheets['S4 Attribute Metrics']=grouped_table(attrgroups,['Records','Epsilon','Attribute','Unit'])
    sheets['S4 Attribute Trials']=[['Records','Epsilon','Attribute','Unit','Trial']+list(next(iter(next(iter(attrgroups.values())).values())).keys())]
    ak=sheets['S4 Attribute Trials'][0][5:]
    for k,tt in attrgroups.items():
        for t,v in tt.items():sheets['S4 Attribute Trials'].append(list(k)+[t]+[v.get(m) for m in ak])
    sheets['Aggregate DP Accuracy']=grouped_table(agg,['Category','Records','Epsilon'])
    agg_ak=list(next(iter(next(iter(agg.values())).values())).keys());sheets['Aggregate DP Trials']=[['Category','Records','Epsilon','Trial']+agg_ak]
    for k,tt in agg.items():
        for t,v in tt.items():sheets['Aggregate DP Trials'].append(list(k)+[t]+[v.get(m) for m in agg_ak])
    # Privacy/utility reports reproduce the DPC-6 IL equation (MSE native squared units), not an invented percentage.
    sheets['Aggregate DP Utility']=[['Category','Records','Epsilon','Trials','True count','Mean signed noise','MAE','IL=MSE','RMSE','Empirical sample variance','Expected MAE','Expected MSE / variance','Relative MAE (%)','Expected relative MAE (%)','95% abs noise radius','Within 1 count (%)','Within 2 counts (%)','Within 5 counts (%)','Negative trials','Above cohort trials']]
    for (c,n,e),tt in agg.items():
        v=list(tt.values());m=lambda k:mean([x[k] for x in v]);noises=[x['mean_noise'] for x in v]
        sheets['Aggregate DP Utility'].append([c,n,e,5,m('true_count'),m('mean_noise'),m('mae'),m('mse'),math.sqrt(m('mse')),st.variance(noises),m('expected_mae'),m('expected_mse'),m('relative_error_pct'),m('expected_relative_error_pct'),m('theoretical_95pct_absolute_noise_radius'),m('within_1_counts_pct'),m('within_2_counts_pct'),m('within_5_counts_pct'),sum(x['negative_trial'] for x in v),sum(x['above_observed_cohort_trial'] for x in v)])
    sheets['Record DP Utility']=[['Records','Epsilon','Attribute','Unit','Trials','Valid observations','Missing observations','Mean noise','Mean MAE','IL=MSE','Mean trial RMSE','Mean sample noise variance','Expected MAE','Expected MSE / variance','Mean MAPE (%)','Expected MAPE (%)','Within 1 unit (%)','Within 2 units (%)','Within 5 units (%)','Within 10 units (%)','Negatives','Nonpositive','Original nonpositive','Positive to nonpositive','Pooled RMSE','Pooled noise variance','Pooled perturbed median','Pooled original median','95% abs noise radius']]
    for (n,e,attr,unit),tt in attrgroups.items():
        v=list(tt.values());m=lambda k:mean([x[k] for x in v]);p=pool[n,e,attr];z=p['noise']
        sheets['Record DP Utility'].append([n,e,attr,unit,5,sum(x['valid_count'] for x in v),sum(x['missing_count'] for x in v),m('mean_noise'),m('mae'),m('mse'),m('rmse'),m('sample_noise_variance'),m('expected_mae'),m('expected_mse'),m('mape_pct'),m('expected_mape_pct'),*[m(f'within_{k}_pct') for k in (1,2,5,10)],*[sum(x[k] for x in v) for k in ('negative_outputs','nonpositive_outputs','original_nonpositive','positive_to_nonpositive')],math.sqrt(st.mean(x*x for x in z)) if z else None,st.variance(z) if len(z)>1 else None,st.median(p['y']) if z else None,st.median(p['x']) if z else None,m('theoretical_95pct_absolute_noise_radius')])
    # Illustrative historical shortlist rule, not a privacy guarantee.
    def pick(items,limit):
        e=[ep for ep,emp,theo in items if emp is not None and emp<=limit]
        t=[ep for ep,emp,theo in items if theo is not None and theo<=limit]
        both=[ep for ep in e if ep in t];return [min(e) if e else None,min(t) if t else None,min(both) if both else None]
    sh=[['Scope','Category or attribute','Records','Criterion','Empirical minimum epsilon','Expected minimum epsilon','Both minimum epsilon']]
    for c in CATS:
        for n in NS:
            items=[];q=agg[c,n,EPS[0]][1]['true_count'];limit=15 if q>0 else 2
            for e in EPS:
                v=agg[c,n,e].values();items.append((e,mean([x['relative_error_pct' if q>0 else 'mae'] for x in v]),mean([x['expected_relative_error_pct' if q>0 else 'expected_mae'] for x in v])))
            sh.append(['Aggregate',c,n,'Relative MAE <= 15%' if q>0 else 'MAE <= 2 counts',*pick(items,limit)])
    for attr,unit in zip(ATTRS,UNITS):
        for n in NS:
            items=[(e,mean([x['mape_pct'] for x in attrgroups[n,e,attr,unit].values()]),mean([x['expected_mape_pct'] for x in attrgroups[n,e,attr,unit].values()])) for e in EPS]
            sh.append(['Record',attr,n,'MAPE <= 15%',*pick(items,15)])
    for attr,unit in zip(ATTRS,UNITS):
        items=[]
        for e in EPS:
            emp=[mean([x['mape_pct'] for x in attrgroups[n,e,attr,unit].values()]) for n in NS]
            exp=[mean([x['expected_mape_pct'] for x in attrgroups[n,e,attr,unit].values()]) for n in NS]
            items.append((e,max(emp) if None not in emp else None,max(exp) if None not in exp else None))
        sh.append(['Record all sizes',attr,'All','MAPE <= 15% at every size',*pick(items,15)])
    sheets['Epsilon Shortlist']=sh
    mix=[['Candidate','Records','Attribute','Epsilon','Observed marginal MAPE (%)','Expected marginal MAPE (%)','Observed marginal IL=MSE','Scope']]
    for label,config in [('DPC6 candidate A',[2,.5,.5,.5]),('DPC6 candidate B',[2,.5,1,.5])]:
        for n in NS:
            for attr,unit,e in zip(ATTRS,UNITS,config):
                v=attrgroups[n,e,attr,unit].values();mix.append([label,n,attr,e,mean([x['mape_pct'] for x in v]),mean([x['expected_mape_pct'] for x in v]),mean([x['mse'] for x in v]),'Marginal same-epsilon results only; no joint release'])
    sheets['Mixed Epsilon Marginals']=mix
    # Within-new-run S1 plaintext vs S2 AES overhead, never historical DES.
    overhead=[['Category','Algorithm','Records','Metric','S1 plaintext mean','S2 encrypted mean','Difference','Change (%)']]
    for c in CATS:
        for n in NS:
            x=comp['S1',c,'NONE',n,None];y=comp['S2',c,ALGO[c],n,None]
            for m in sorted(set.intersection(set(x[1]),set(y[1]))):
                v=mean([x[t].get(m) for t in T]);w=mean([y[t].get(m) for t in T])
                if v is not None and w is not None:overhead.append([c,ALGO[c],n,m,v,w,w-v,ratio(w-v,v,100)])
    sheets['New S1 S2 Overhead']=overhead
    sheets['Methods']=[['Metric or decision','Formula / interpretation'],['Timing','Active fetch = record count / active throughput x 1000 ms; sustained throughput includes programmed pause'],['Derived metrics','Per-record/KiB = measured time, size or gas divided by records/original KiB; encryption share = encryption time / total insert time; S3 decryption share uses active fetch'],['Branch processing','Anonymization + JSON or query + DP + JSON divided by corresponding active branch time (trial-level shares)'],['Information loss','MSE in native squared units; relative MAE and MAPE are separate percentages'],['Aggregate accuracy','Within 1, 2, 5 absolute count units, not percentage distance. True count and noise remain private'],['Record accuracy','Within 1, 2, 5, 10 native units; positive original values only for MAPE and expected MAPE'],['Laplace','b=Delta/epsilon, expected MAE=b, MSE=2b^2, tolerance expectation=100(1-exp(-k/b)), absolute 95% radius=b ln(20)'],['Epsilon shortlist','Exploratory empirical and expected <=15% error; for zero exact counts use <=2-count MAE. Not approved budget or joint DP guarantee'],['S4 assumed sensitivity','10 for each field; not proven patient-level DP sensitivity. Unbounded outputs retained'],['Five trials','Sample SD / t CI; empirical variance noisy; no clinical validation'],['No historical comparison','S1 vs S2 only within new run. No DES data values used'],['Privacy','No original/perturbed individual records or patient IDs in master workbook. Private internal evaluation; no external use without disclosure review']]
    out.mkdir(parents=True);charts=out/'charts';charts.mkdir()
    for path in (src/'charts').glob('*.png'):shutil.copy2(path,charts/path.name)
    for name,table in sheets.items():write(out/(name.lower().replace(' ','_')+'.csv'),table)
    (out/'workbook_data.json').write_text(json.dumps(sheets,allow_nan=False),encoding='utf-8')
    # S4 and accuracy figures; each chart uses the compiled same-trial means and theoretical curve where meaningful.
    def xlabel(ax):ax.set_xscale('log');ax.set_xticks(EPS,labels=[f'{e:g}' for e in EPS]);ax.tick_params(axis='x',labelrotation=35);ax.set_xlabel('Epsilon');ax.grid(axis='y',alpha=.2)
    def graph_record(m,theory=None):
        fig,axes=plt.subplots(2,2,figsize=(10,7))
        for ax,attr,unit in zip(axes.flat,ATTRS,UNITS):
            for n,color in zip(NS,['#176B87','#C36D22','#7362A2']):
                yy=[mean([v.get(m) for v in attrgroups[n,e,attr,unit].values()]) for e in EPS]
                ax.plot(EPS,yy,marker='o',label=f'n={n}',color=color)
                if theory:
                    yy=[mean([v.get(theory) for v in attrgroups[n,e,attr,unit].values()]) for e in EPS]
                    ax.plot(EPS,yy,color=color,linestyle='--',alpha=.65)
            xlabel(ax);ax.set_title(attr+' ('+unit+')');ax.legend(fontsize=8)
        fig.suptitle('S4 '+m.replace('_',' ').title()+(' (dashed: analytical expectation)' if theory else ''))
        fig.tight_layout();fig.savefig(charts/('S4_'+m+'.png'),dpi=160);plt.close(fig)
    for m,th in [('mae','expected_mae'),('mse','expected_mse'),('rmse','expected_rmse'),('mape_pct','expected_mape_pct'),('sample_noise_variance','theoretical_variance'),('nonpositive_pct',None)]+[(f'within_{k}_pct',f'expected_within_{k}_pct') for k in (1,2,5,10)]:graph_record(m,th)
    for m in ['fetch_rpc_total_ms','decryption_total_ms','perturbation_ms','active_retrieval_and_perturbation_ms','stage_wall_ms','excel_export_ms','fetch_records_per_sec','fetch_sustained_records_per_sec','rpc_latency_mean_ms','rpc_total_body_bytes','python_sampled_peak_rss_mib','ganache_sampled_peak_rss_mib','python_cpu_pct_host_capacity','ganache_cpu_pct_host_capacity','perturbation_records_per_sec','perturbation_share_pct']:
        fig,ax=plt.subplots(figsize=(7,4.5))
        for n,color in zip(NS,['#176B87','#C36D22','#7362A2']):
            ax.plot(EPS,[mean([v.get(m) for v in s4perf[n,e].values()]) for e in EPS],marker='o',label=f'n={n}',color=color)
        xlabel(ax);ax.legend();ax.set_title('S4 '+m.replace('_',' ').title());fig.tight_layout();fig.savefig(charts/('S4_'+m+'.png'),dpi=160);plt.close(fig)
    for m in ['within_1_counts_pct','within_2_counts_pct','within_5_counts_pct','relative_error_pct','mae','mse']:
        fig,axes=plt.subplots(1,3,figsize=(13,4.3))
        for c,ax in zip(CATS,axes):
            for n,color in zip(NS,['#176B87','#C36D22','#7362A2']):
                ax.plot(EPS,[mean([v.get(m) for v in agg[c,n,e].values()]) for e in EPS],marker='o',label=f'n={n}',color=color)
                expected='expected_'+m
                if expected in agg[c,n,EPS[0]][1]:
                    ax.plot(EPS,[mean([v.get(expected) for v in agg[c,n,e].values()]) for e in EPS],color=color,linestyle='--',alpha=.65)
            xlabel(ax);ax.set_title(c);ax.legend(fontsize=8)
        fig.suptitle('S3 '+m.replace('_',' ').title()+' (dashed: expectation)');fig.tight_layout();fig.savefig(charts/('S3_derived_'+m+'.png'),dpi=160);plt.close(fig)
    audit={'complete_case_rows':len(rawcomp),'s1_s3_cases':len(rows),'s4_cases':len(s4case),'s4_attribute_trials':len(s4attrs),'s4_attribute_groups':len(attrgroups),'s4_performance_groups':len(s4perf),'aggregate_dp_groups':len(agg),'charts':len(list(charts.glob('*.png'))),'workbook_tabs':len(sheets),'metric_summary_rows':len(sheets['Complete Metric Summary'])-1,'no_historical_des_measurements_used':True}
    (out/'complete_audit.json').write_text(json.dumps(audit,indent=2),encoding='utf-8');print(json.dumps(audit))
if __name__=='__main__':main()
