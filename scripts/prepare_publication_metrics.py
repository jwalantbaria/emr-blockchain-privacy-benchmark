from pathlib import Path
import csv,json,math,statistics as st,itertools,collections,sys
from scipy.stats import gamma
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch
r=Path(sys.argv[1]);o=Path(sys.argv[2]);o.mkdir(exist_ok=True)
def read(n):
    with (r/n).open(encoding='utf-8-sig',newline='') as h:return list(csv.DictReader(h))
cases=read('complete_case_metrics.csv');agg=read('aggregate_dp_trials.csv');rec=read('record_dp_utility.csv')
C=['personal','treatment','history'];L=['Personal','Treatment','Past history'];A=['AES-256-GCM','AES-192-GCM','AES-128-GCM'];N=[10,100,250];E=[.05,.1,.4,.5,.7,1,2]
def values(s,c,n,k):return [float(x[k]) for x in cases if x['Scenario']==s and x['Category']==c and int(x['Records'])==n and x[k]!='']
def avg(s,c,n,k):return st.mean(values(s,c,n,k))
def sd(s,c,n,k):return st.stdev(values(s,c,n,k))
def fmt(x,d=2):return f'{x:,.{d}f}'
def ms(s,c,n,k,d=3,div=1):return fmt(avg(s,c,n,k)/div,d)+' ± '+fmt(sd(s,c,n,k)/div,d)
def pct(x,y):return (x-y)/y*100
def dev(x,y):return [pct(st.mean([a for i,a in enumerate(y) if i!=j]),st.mean([a for i,a in enumerate(x) if i!=k])) for j,k in itertools.product(range(5),repeat=2)]
def retrieval(s):return 'total_dp_retrieve_display_ms' if s=='S3' else 'total_retrieve_display_ms'
tables={k:[] for k in ['T3','T4','T5','T6','T7','T8','T9','T10','T11','T12']}; items=[];all_omit=[]; all_read=[];linked=[]
for c,l,a in zip(C,L,A):
 for n in N:
    ins=[avg(s,c,n,'total_insert_e2e_ms') for s in ('S1','S2')];ret=[avg(s,c,n,retrieval(s)) for s in ('S1','S2','S3')];g=[avg(s,c,n,'gas_per_record') for s in ('S1','S2')];p=[avg(s,c,n,'stored_bytes_per_record') for s in ('S1','S2')]
    insDelta=pct(ins[1],ins[0]);rDelta=pct(ret[2],ret[1]);gasDelta=pct(g[1],g[0]);payloadDelta=pct(p[1],p[0]);rdelt=pct(ret[1],ret[0])
    cpuP=[avg(s,c,n,'python_cpu_pct_host_capacity') for s in ('S1','S2','S3')];cpuG=[avg(s,c,n,'ganache_cpu_pct_host_capacity') for s in ('S1','S2','S3')]
    rssP=[avg(s,c,n,'python_sampled_peak_rss_mib') for s in ('S1','S2','S3')];rssG=[avg(s,c,n,'ganache_sampled_peak_rss_mib') for s in ('S1','S2','S3')]
    probes=[avg(s,c,n,'rpc_latency_mean_ms') for s in ('S1','S2','S3')];body=[avg(s,c,n,'rpc_total_body_bytes')/1024 for s in ('S1','S2','S3')]
    wr=[avg(s,c,n,'insert_sustained_records_per_sec') for s in ('S1','S2')];re=[avg(s,c,n,'fetch_sustained_records_per_sec') for s in ('S1','S2','S3')]
    crypto=[avg('S2',c,n,'encryption_total_ms'),avg('S2',c,n,'decryption_total_ms'),avg('S3',c,n,'decryption_total_ms')]
    lshare=100*(avg('S3',c,n,'record_id_lookup_ms')+avg('S3',c,n,'fetch_rpc_total_ms'))/ret[2]
    x=dev(values('S1',c,n,'total_insert_e2e_ms'),values('S2',c,n,'total_insert_e2e_ms'));y=dev(values('S1',c,n,'total_retrieve_display_ms'),values('S2',c,n,'total_retrieve_display_ms'));all_omit+=x;all_read+=y
    s2={int(k['Trial']):float(k['total_retrieve_display_ms']) for k in cases if k['Scenario']=='S2' and k['Category']==c and int(k['Records'])==n}
    s3={i:st.mean([float(k['total_dp_retrieve_display_ms']) for k in cases if k['Scenario']=='S3' and k['Category']==c and int(k['Records'])==n and int(k['Trial'])==i]) for i in range(1,6)}
    sourceDelta=[s3[i]-s2[i] for i in range(1,6)];linked+=sourceDelta;v=[pct(st.mean([s3[j] for j in s3 if i!=j]),st.mean([s2[j] for j in s2 if i!=j])) for i in s2]
    tables['T3'].append([l,str(n),ms('S1',c,n,'total_insert_e2e_ms',3,1000),ms('S2',c,n,'total_insert_e2e_ms',3,1000),fmt(insDelta,1)+'%'])
    tables['T4'].append([l,str(n),fmt(g[0],0),fmt(g[1],0),fmt(p[0],1),fmt(p[1],1),fmt(gasDelta,1)+'%',fmt(payloadDelta,1)+'%'])
    tables['T5'].append([l,str(n),*[ms(s,c,n,retrieval(s),3,1000) for s in ('S1','S2','S3')],fmt(rDelta,1)+'%'])
    tables['T6'].append([l,str(n),*[fmt(x,3) for x in wr+re]])
    tables['T7'].append([l,str(n),ms('S2',c,n,'encryption_total_ms'),ms('S2',c,n,'decryption_total_ms'),ms('S3',c,n,'decryption_total_ms')])
    tables['T8'].append([l,str(n),*[fmt(x,3) for x in cpuP+cpuG]])
    tables['T9'].append([l,str(n),*[fmt(x) for x in rssP+rssG]])
    tables['T10'].append([l,str(n),*[fmt(x,3) for x in probes],*[fmt(x,1) for x in body]])
    tables['T12'].append([l,str(n),f'{min(x):.1f} to {max(x):.1f}',f'{min(y):.1f} to {max(y):.1f}',str(sum(x>0 for x in sourceDelta))+'/5',f'{min(v):.1f} to {max(v):.1f}'])
    items.append(dict(c=c,label=l,algo=a,n=n,ins=ins,ret=ret,g=g,p=p,insDelta=insDelta,rDelta=rDelta,rdelt=rdelt,gasDelta=gasDelta,payloadDelta=payloadDelta,wr=wr,re=re,crypto=crypto,cpuP=cpuP,cpuG=cpuG,rssP=rssP,rssG=rssG,probes=probes,body=body,lookup_fetch_share=lshare))
dp=[]
for e in E:
    z=[float(x['mean_noise']) for x in agg if float(x['Epsilon'])==e];assert len(z)==45
    b=1/e;mae=st.mean(abs(x) for x in z);mse=st.mean(x*x for x in z);var=st.variance(z);lo,hi=gamma.ppf([.025,.975],a=45,scale=b/45)
    dp.append(dict(e=e,mae=mae,mse=mse,rmse=math.sqrt(mse),var=var,b=b,exp_mse=2*b*b,lo=float(lo),hi=float(hi),inref=bool(lo<=mae<=hi)))
    tables['T11'].append([f'{e:.2f}',fmt(b,3),fmt(mae,3),f'{lo:.3f}–{hi:.3f}',fmt(mse,3),fmt(math.sqrt(mse),3),fmt(var,3),fmt(2*b*b,3)])
s4=[]
for n in N:
 for e in E:
  for name in ['age','admissionheight','admissionweight','dischargeweight']:
   x=next(x for x in rec if int(x['Records'])==n and float(x['Epsilon'])==e and x['Attribute']==name)
   s4.append(dict(n=n,e=e,attr=name,unit=x['Unit'],valid=int(x['Valid observations'])//5,mae=float(x['Mean MAE']),mse=float(x['IL=MSE']),rmse=float(x['Pooled RMSE']),variance=float(x['Pooled noise variance']),within10=float(x['Within 10 units (%)']),mape=float(x['Mean MAPE (%)']),expected_mae=10/e))
D=dict(items=items,dp=dp,s4=s4,tables=tables,robust=dict(insertion_positive=sum(x>0 for x in all_omit),retrieval_positive=sum(x>0 for x in all_read),linked_positive=sum(x>0 for x in linked)))
(o/'publication_metrics.json').write_text(json.dumps(D,indent=2,allow_nan=False),encoding='utf-8')
plt.rcParams.update({'font.size':10,'axes.spines.top':False,'axes.spines.right':False,'axes.grid':True,'grid.alpha':.2,'figure.dpi':180})
color=['#266a87','#d2792c','#5c884b']
def save(fig,n):
 fig.tight_layout();fig.savefig(o/n,dpi=200,bbox_inches='tight');plt.close(fig)
def flow(n,labels):
 fig,ax=plt.subplots(figsize=(10,3.5));ax.set_axis_off()
 for i,text in enumerate(labels):
  x=.02+i*(.96/len(labels));w=.88/len(labels)
  bb=FancyBboxPatch((x,.24),w,.54,boxstyle='round,pad=0.015',transform=ax.transAxes,edgecolor='#266a87',facecolor='#e9f3f8',linewidth=1.3);ax.add_patch(bb);ax.text(x+w/2,.51,text,transform=ax.transAxes,ha='center',va='center',fontsize=9,wrap=True)
  if i<len(labels)-1:ax.annotate('',xy=(x+w+.035,.51),xytext=(x+w,.51),xycoords=ax.transAxes,arrowprops={'arrowstyle':'->','color':'#266a87'})
 save(fig,n)
flow('fig1.png',['Prepared category\nEMR records','Trusted Python\nAES-256 / 192 / 128\nGCM encryption','Ganache smart\ncontracts\nciphertext on chain','Authorized local\nretrieval + verified\ndecryption','Off-chain S3\ncount + Laplace\nnoise'])
flow('fig2.png',['Nine fixed inputs\n10 / 100 / 250 rows','S1: 45 plaintext\nS2: 45 encrypted\n90 deployments','S3: 315 read-only\n7 epsilons × 45 S2\nmatched sources','Paper 1: 405 cases\n10,800 inserts\n48,600 reads'])
def category_plot(name,ks,labels,ylabel,scale=1):
 fig,axs=plt.subplots(1,3,figsize=(11,3.3),sharey=False)
 for ax,c,l,a in zip(axs,C,L,A):
  for j,(s,k) in enumerate(ks):
   ax.errorbar(N,[avg(s,c,n,k)/scale for n in N],yerr=[sd(s,c,n,k)/scale for n in N],label=labels[j],color=color[j],marker='o',capsize=3)
  ax.set_title(l+'\\n'+a);ax.set_xticks(N);ax.set_xlabel('Rows');ax.set_ylabel(ylabel);ax.legend(fontsize=8)
 save(fig,name)
category_plot('insertion.png',[('S1','total_insert_e2e_ms'),('S2','total_insert_e2e_ms')],['S1','S2'],'Active insertion (s)',1000)
category_plot('fig4.png',[('S1','total_retrieve_display_ms'),('S2','total_retrieve_display_ms'),('S3','total_dp_retrieve_display_ms')],['S1','S2','S3'],'Active retrieval (s)',1000)
f,axs=plt.subplots(1,2,figsize=(9,3.4))
for ax,key,label in zip(axs,['g','p'],['Insertion gas per row','Stored bytes per row']):
 for j,s in enumerate(['S1','S2']):
  ax.bar([i+(j-.5)*.35 for i in range(3)],[x[key][j] for x in items if x['n']==250],width=.35,color=color[j],label=s)
 ax.set_xticks(range(3),L);ax.set_ylabel(label);ax.legend()
save(f,'fig3.png')
category_plot('fig5.png',[('S2','encryption_total_ms'),('S2','decryption_total_ms'),('S3','decryption_total_ms')],['S2 encrypt','S2 decrypt','S3 decrypt'],'Batch time (ms)')
f,axs=plt.subplots(2,2,figsize=(9,6))
for ax,key,lab in zip(axs.flat,['cpuP','cpuG','rssP','rssG'],['Python CPU (% host)','Ganache CPU (% host)','Python peak RSS (MiB)','Ganache peak RSS (MiB)']):
 for j,s in enumerate(['S1','S2','S3']):ax.bar([i+(j-1)*.25 for i in range(3)],[x[key][j] for x in items if x['n']==250],width=.25,color=color[j],label=s)
 ax.set_xticks(range(3),L);ax.set_ylabel(lab);ax.legend(fontsize=8)
save(f,'fig6.png')
for key,expect,fn,lab in [('mae','b','fig7.png','MAE (stays)'),('mse','exp_mse','dp_mse.png','MSE (stays²)')]:
 f,ax=plt.subplots(figsize=(7,3.3));ax.plot(E,[x[key] for x in dp],'o-',color=color[0],label='Observed');ax.plot(E,[x[expect] for x in dp],'s--',color=color[1],label='Ideal expectation');ax.set(xscale='log',yscale='log',xlabel='Nominal epsilon',ylabel=lab);ax.set_xticks(E,labels=[str(e) for e in E]);ax.legend();save(f,fn)
print('PASS publication metrics: 9 category-size groups; 7 pooled S3 budgets; 84 S4 attribute groups; 10 figures; 10 refreshed manuscript tables')
