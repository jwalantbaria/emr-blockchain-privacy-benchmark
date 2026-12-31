from pathlib import Path
import csv,json,statistics as st,math
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch
from collections import defaultdict
import argparse
ap=argparse.ArgumentParser()
ap.add_argument('--complete-results',type=Path,required=True)
ap.add_argument('--publication-metrics',type=Path,required=True)
ap.add_argument('--output',type=Path,required=True)
args=ap.parse_args()
src=args.complete_results;root=args.output;figdir=root/'Figures';tmp=root;preview=root/'figure_previews'
figdir.mkdir(parents=True,exist_ok=False);preview.mkdir(parents=True,exist_ok=False)
D=json.loads(args.publication_metrics.read_text(encoding='utf8'))
items=D['items'];dp=D['dp']
N=[10,100,250];E=[.05,.1,.4,.5,.7,1,2];C=['personal','treatment','history'];L=['Personal','Treatment','Past history'];A=['AES-256-GCM','AES-192-GCM','AES-128-GCM'];CL=['#266a87','#d2792c','#5c884b'];CL2=['#176B87','#C36D22','#7362A2']
plt.rcParams.update({'font.size':10,'axes.spines.top':False,'axes.spines.right':False,'axes.grid':True,'grid.alpha':.2,'pdf.fonttype':42,'ps.fonttype':42,'svg.fonttype':'path'})
audit={}
def read(n): 
    with (src/n).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
def save(fig,n,tight=True):
    fig.tight_layout()
    kw={'bbox_inches':'tight'} if tight else {}
    fig.savefig(figdir/f'Figure_{n:02}.pdf',**kw)
    fig.savefig(preview/f'Figure_{n:02}.png',dpi=300,**kw)
    plt.close(fig)
def flow(n,labels):
    fig,ax=plt.subplots(figsize=(10,3.5));ax.set_axis_off()
    for i,text in enumerate(labels):
        x=.02+i*(.96/len(labels));w=.88/len(labels)
        bb=FancyBboxPatch((x,.24),w,.54,boxstyle='round,pad=0.015',transform=ax.transAxes,edgecolor='#266a87',facecolor='#e9f3f8',linewidth=1.3);ax.add_patch(bb);ax.text(x+w/2,.51,text,transform=ax.transAxes,ha='center',va='center',fontsize=9,wrap=True)
        if i<len(labels)-1:ax.annotate('',xy=(x+w+.035,.51),xytext=(x+w,.51),xycoords=ax.transAxes,arrowprops={'arrowstyle':'->','color':'#266a87'})
    save(fig,n);audit[str(n)]={'source':'Existing workflow labels (original preparation script)','labels':labels}
flow(1,['Prepared category\nEMR records','Trusted Python\nAES-256 / 192 / 128\nGCM encryption','Ganache smart\ncontracts\nciphertext on chain','Authorized local\nretrieval + verified\ndecryption','Off-chain S3\ncount + Laplace\nnoise'])
flow(2,['Nine fixed inputs\n10 / 100 / 250 rows','S1: 45 plaintext\nS2: 45 encrypted\n90 deployments','S3: 315 read-only\n7 epsilons x 45 S2\nmatched sources','Paper 1: 405 cases\n10,800 inserts\n48,600 reads'])
f,axs=plt.subplots(1,2,figsize=(9,3.4))
for ax,key,label in zip(axs,['g','p'],['Insertion gas per row','Stored bytes per row']):
    for j,s in enumerate(['S1','S2']):ax.bar([i+(j-.5)*.35 for i in range(3)],[x[key][j] for x in items if x['n']==250],width=.35,color=CL[j],label=s)
    ax.set_xticks(range(3),L);ax.set_ylabel(label);ax.legend()
save(f,3);audit['3']={'source':'publication_metrics.json, 250 rows','values':[{k:x[k] for k in ['c','g','p']} for x in items if x['n']==250]}
# Only the timing columns used in original figures, not medical records or query responses.
cols={'total_retrieve_display_ms','total_dp_retrieve_display_ms','encryption_total_ms','decryption_total_ms'}
g=defaultdict(list)
with (src/'complete_case_metrics.csv').open(encoding='utf-8-sig',newline='') as h:
    for x in csv.DictReader(h):
        for k in cols:
            if x.get(k,'')!='':g[x['Scenario'],x['Category'],int(x['Records']),k].append(float(x[k]))
def catplot(n,ks,labels,ylabel,scale=1):
    fig,axs=plt.subplots(1,3,figsize=(11,3.3),sharey=False);points=[]
    for ax,c,l,a in zip(axs,C,L,A):
        for j,(s,k) in enumerate(ks):
            vals=[g[s,c,nr,k] for nr in N];assert all(len(v)==(35 if s=='S3' else 5) for v in vals)
            y=[st.mean(v)/scale for v in vals];sd=[st.stdev(v)/scale for v in vals]
            ax.errorbar(N,y,yerr=sd,label=labels[j],color=CL[j],marker='o',capsize=3)
            points.append({'category':c,'series':labels[j],'mean':y,'sd':sd})
            for nr,m in zip(N,y):
                x=next(q for q in items if q['c']==c and q['n']==nr)
                ix=({'S1':0,'S2':1,'S3':2}[s] if n==4 else j)
                assert abs(m-(x['ret' if n==4 else 'crypto'][ix]/scale))<1e-9
        ax.set_title(l+' ('+a+')');ax.set_xticks(N);ax.set_xlabel('Rows');ax.set_ylabel(ylabel);ax.legend(fontsize=8)
    save(fig,n);audit[str(n)]={'source':'complete_case_metrics.csv; mean/SD reconciled to original metrics','points':points}
catplot(4,[('S1','total_retrieve_display_ms'),('S2','total_retrieve_display_ms'),('S3','total_dp_retrieve_display_ms')],['S1','S2','S3'],'Active retrieval (s)',1000)
catplot(5,[('S2','encryption_total_ms'),('S2','decryption_total_ms'),('S3','decryption_total_ms')],['S2 encrypt','S2 decrypt','S3 decrypt'],'Batch time (ms)')
f,axs=plt.subplots(2,2,figsize=(9,6))
for ax,key,lab in zip(axs.flat,['cpuP','cpuG','rssP','rssG'],['Python CPU (% host)','Ganache CPU (% host)','Python peak RSS (MiB)','Ganache peak RSS (MiB)']):
    for j,s in enumerate(['S1','S2','S3']):ax.bar([i+(j-1)*.25 for i in range(3)],[x[key][j] for x in items if x['n']==250],width=.25,color=CL[j],label=s)
    ax.set_xticks(range(3),L);ax.set_ylabel(lab);ax.legend(fontsize=8)
save(f,6);audit['6']={'source':'publication_metrics.json; 250 rows','values':[{k:x[k] for k in ('c','cpuP','cpuG','rssP','rssG')} for x in items if x['n']==250]}
f,ax=plt.subplots(figsize=(7,3.3));ax.plot(E,[x['mae'] for x in dp],'o-',color=CL[0],label='Observed');ax.plot(E,[x['b'] for x in dp],'s--',color=CL[1],label='Ideal expectation');ax.set(xscale='log',yscale='log',xlabel='Nominal epsilon',ylabel='MAE (stays)');ax.set_xticks(E,labels=[str(e) for e in E]);ax.legend();save(f,7);audit['7']={'source':'publication_metrics.json','observed':[x['mae'] for x in dp],'expected':[x['b'] for x in dp]}
# Match original analysis implementation, using the already compiled condition summaries.
plt.rcdefaults();plt.rcParams.update({'pdf.fonttype':42,'ps.fonttype':42,'svg.fonttype':'path'})
lookup={(x['Scenario'],x['Category'],int(x['Records']),x['Metric']):x for x in read('metric_summary.csv') if x['Epsilon']==''}
def baseplot(n,m):
    fig,axs=plt.subplots(1,3,figsize=(13,4.3),sharey=False);points=[]
    for c,l,a,ax in zip(C,L,A,axs):
        for s,color in zip(['S1','S2'],CL2):
            xx=[nr for nr in N if (s,c,nr,m) in lookup and lookup[s,c,nr,m]['Mean']!='']
            if xx:
                vv=[lookup[s,c,nr,m] for nr in xx];yy=[float(v['Mean']) for v in vv];ss=[float(v['Sample SD'] or 0) for v in vv]
                ax.errorbar(xx,yy,yerr=ss,marker='o',capsize=3,label=s,color=color);points.append({'category':c,'scenario':s,'N':xx,'mean':yy,'sd':ss})
        ax.set_xticks(N);ax.set_xlabel('Records');ax.set_title(l+' ('+a+')',fontsize=10);ax.set_ylabel('records/s' if n==8 else '%');ax.grid(axis='y',alpha=.2);ax.legend(fontsize=8)
    fig.suptitle(m.replace('_',' ').title()+' (S1 / S2)');save(fig,n,False);audit[str(n)]={'source':'metric_summary.csv','points':points}
baseplot(8,'insert_sustained_records_per_sec');baseplot(9,'ciphertext_expansion_pct')
agg={(x['Category'],int(x['Records']),float(x['Epsilon']),x['Metric']):float(x['Mean']) for x in read('aggregate_dp_accuracy.csv') if x['Mean']!=''}
def xlabel(ax):
    ax.set_xscale('log');ax.set_xticks(E,labels=[f'{e:g}' for e in E]);ax.tick_params(axis='x',labelrotation=35);ax.set_xlabel('Epsilon');ax.grid(axis='y',alpha=.2)
fig,axes=plt.subplots(1,3,figsize=(13,4.3));points=[]
for c,ax in zip(C,axes):
    for nr,color in zip(N,CL2):
        yy=[agg[c,nr,e,'within_5_counts_pct'] for e in E];theory=[agg[c,nr,e,'expected_within_5_counts_pct'] for e in E]
        ax.plot(E,yy,marker='o',label=f'n={nr}',color=color);ax.plot(E,theory,color=color,linestyle='--',alpha=.65)
        points.append({'category':c,'N':nr,'mean':yy,'expected':theory})
    xlabel(ax);ax.set_title(c);ax.legend(fontsize=8)
fig.suptitle('S3 Within 5 Counts Pct (dashed: expectation)');save(fig,10,False);audit['10']={'source':'aggregate_dp_accuracy.csv','points':points}
attr={(int(x['Records']),float(x['Epsilon']),x['Attribute'],x['Metric']):float(x['Mean']) for x in read('s4_attribute_metrics.csv') if x['Mean']!=''}
ATTRS=['age','admissionheight','admissionweight','dischargeweight'];UNITS=['years','cm','kg','kg']
for n,m,theory in [(11,'mae','expected_mae'),(12,'mse','expected_mse'),(13,'sample_noise_variance','theoretical_variance'),(14,'within_10_pct','expected_within_10_pct')]:
    fig,axes=plt.subplots(2,2,figsize=(10,7));points=[]
    for ax,at,u in zip(axes.flat,ATTRS,UNITS):
        for nr,color in zip(N,CL2):
            yy=[attr[nr,e,at,m] for e in E];th=[attr[nr,e,at,theory] for e in E];ax.plot(E,yy,marker='o',label=f'n={nr}',color=color);ax.plot(E,th,color=color,linestyle='--',alpha=.65)
            points.append({'attribute':at,'N':nr,'mean':yy,'expected':th})
        xlabel(ax);ax.set_title(at+' ('+u+')');ax.legend(fontsize=8)
    fig.suptitle('S4 '+m.replace('_',' ').title()+' (dashed: analytical expectation)');save(fig,n,False);audit[str(n)]={'source':'s4_attribute_metrics.csv','points':points}
perf={(int(x['Records']),float(x['Epsilon']),x['Metric']):float(x['Mean']) for x in read('s4_performance.csv') if x['Mean']!=''}
fig,ax=plt.subplots(figsize=(7,4.5));points=[]
for nr,color in zip(N,CL2):
    y=[perf[nr,e,'perturbation_ms'] for e in E];ax.plot(E,y,marker='o',label=f'n={nr}',color=color);points.append({'N':nr,'mean':y})
xlabel(ax);ax.legend();ax.set_title('S4 Perturbation Ms');save(fig,15,False);audit['15']={'source':'s4_performance.csv','points':points}
# Graphical abstract constructed as a vector schematic, not fabricated research imagery.
fig,ax=plt.subplots(figsize=(13.3,5.4));ax.set_axis_off();ax.set(xlim=(0,1),ylim=(0,1));fig.patch.set_facecolor('white')
def box(x,y,w,h,head,body,color):
    ax.add_patch(FancyBboxPatch((x,y),w,h,boxstyle='round,pad=0.010,rounding_size=.014',facecolor='#F4F8FA',edgecolor=color,linewidth=2))
    ax.text(x+w/2,y+h*.73,head,ha='center',va='center',fontsize=15,fontweight='bold',color=color)
    ax.text(x+w/2,y+h*.36,body,ha='center',va='center',fontsize=12,color='#23364A',linespacing=1.45)
ax.text(.5,.94,'Performance and privacy–utility of encrypted EMR ledger workflows',ha='center',va='center',fontsize=20,fontweight='bold',color='#183B4D')
box(.025,.49,.27,.33,'S1: baseline','Plaintext on-chain storage\nMatched inputs: 10, 100, 250 rows\n45 deployments','#266a87')
box(.365,.49,.27,.33,'S2: protected storage','AES-256/192/128-GCM\nCategory-specific ciphertext\n45 matched deployments','#266a87')
box(.705,.49,.27,.33,'S3: live aggregate','Read and decrypt in trusted app\nSensitivity-one count + Laplace noise\n315 linked read-only cases','#5c884b')
for x in (.295,.635):ax.annotate('',xy=(x+.062,.655),xytext=(x+.006,.655),arrowprops=dict(arrowstyle='-|>',lw=2,color='#496B7A'))
ax.text(.5,.42,'405 primary cases  •  10,800 verified insertions  •  48,600 verified row retrievals',ha='center',fontsize=13,fontweight='bold',color='#183B4D')
box(.025,.10,.27,.23,'Insertion time','+25.2–34.8% vs plaintext\nat 250 rows','#A45C20')
box(.365,.10,.27,.23,'Gas per row','+38.1–41.0% vs plaintext\nat 250 rows','#A45C20')
box(.705,.10,.27,.23,'Count MAE',f"{dp[0]['mae']:.3f} to {dp[-1]['mae']:.3f} stays\nNominal epsilon 0.05 to 2",'#5c884b')
ax.text(.5,.025,'Local sequential benchmark; ideal-model utility comparison, not a formal implementation DP guarantee.',ha='center',fontsize=10,color='#465C69')
fig.savefig(root/'Graphical_Abstract.pdf',bbox_inches='tight',pad_inches=.10)
fig.savefig(preview/'Graphical_Abstract.png',dpi=200,bbox_inches='tight',pad_inches=.10)
plt.close(fig)
(tmp/'figure_value_audit.json').write_text(json.dumps(audit,indent=2),encoding='utf8')
print('Vector figures created:',len(list(figdir.glob('Figure_*.pdf'))),'and graphical abstract.')

