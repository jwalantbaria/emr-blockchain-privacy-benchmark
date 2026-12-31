"""DPC-6-compatible numerical perturbation, for INTERNAL evaluation only."""
import math, statistics
from crypto_utils import laplace_noise
from csv_inputs import number

SENSITIVITY=10.0
ATTRIBUTES=(('age','Age'),('admissionheight','Height'),('admissionweight','Weight'),('dischargeweight','DisWeight'))
META=(('uniquepid','uniquePid'),('patientunitstayid','unitStayId'),('patienthealthsystemstayid','systemStayId'),('gender','gender'),('ethnicity','ethnicity'),('hospitalid','hospitalId'),('wardid','wardId'),('apacheadmissiondx','dx'),('hospitaladmittime24','admitTime'),('hospitaldischargeyear','dischYear'),('hospitaldischargelocation','dischLoc'),('hospitaldischargestatus','dischStatus'))
HEADERS=[h for _,h in META]+[p+h for _,h in ATTRIBUTES for p in ('orig','dp','diff','var')]
ATTR_METRICS=['valid_count','missing_count','mean_noise','sample_noise_variance','mse','mae','rmse','theoretical_variance']
WARNING='INTERNAL ONLY: originals, identifiers and perturbations side by side. Fixed S=10 is a DPC-6 experimental assumption, not a proven dataset-level DP guarantee. Unbounded raw outputs; no clipping. Never release as researcher-facing data.'

def perturb(rows,epsilon,sampler=laplace_noise):
    if not math.isfinite(epsilon) or epsilon<=0:raise ValueError('epsilon must be finite and positive')
    scale=SENSITIVITY/epsilon; out=[]; errors={a:[] for a,_ in ATTRIBUTES}
    for r in rows:
        line=[r[k] for k,_ in META]
        for a,_ in ATTRIBUTES:
            x=number(r[a])
            if x is None:
                if str(r[a]).strip():raise ValueError(f'Non-numeric nonempty {a}; define a policy before continuing')
                line.extend([None]*4);continue
            y=x+sampler(scale);d=x-y
            if not math.isfinite(d) or not math.isfinite(d*d):raise ValueError('Nonfinite output')
            line.extend([x,y,d,d*d]);errors[a].append(-d)
        out.append(line)
    summary=[]
    for a,_ in ATTRIBUTES:
        v=errors[a]; k=len(v); mse=statistics.mean(x*x for x in v) if k else ''
        summary.append(dict(attribute=a,valid_count=k,missing_count=len(rows)-k,mean_noise=statistics.mean(v) if k else '',sample_noise_variance=statistics.variance(v) if k>1 else '',mse=mse,mae=statistics.mean(abs(x) for x in v) if k else '',rmse=math.sqrt(mse) if k else '',theoretical_variance=2*scale*scale))
    return out,summary

def export_excel(path,records,summary,result):
    import xlsxwriter
    from xlsxwriter.utility import xl_col_to_name
    with xlsxwriter.Workbook(str(path),{'strings_to_formulas':False,'strings_to_urls':False}) as wb:
        hdr=wb.add_format({'bold':True,'font_color':'white','bg_color':'#17465A','text_wrap':True,'valign':'vcenter'})
        num=wb.add_format({'num_format':'0.0'});prec=wb.add_format({'num_format':'0.0000'});warn=wb.add_format({'text_wrap':True,'font_color':'#9C281A','bg_color':'#FFF0DD'})
        perf=wb.add_worksheet('Performance Metrics'); sheet=wb.add_worksheet('Patient Records'); extra=wb.add_worksheet('Attribute Statistics')
        perf.set_column('A:A',48);perf.set_column('B:B',25);perf.write_row(0,0,['Parameter','Value'],hdr)
        items=[('Context','RECORD PERTURBATION LIVE FETCH'),('Total Time Taken (ms)',result['stage_wall_ms']),('Initialization Time (ms)',result['initialization_ms']),('Blockchain fetch time (ms)',result['fetch_rpc_total_ms']),('RPC round-trip latency (ms)',result['rpc_latency_mean_ms']),('Throughput (records/s, active fetch/decrypt/lookup)',result['fetch_records_per_sec']),('Python sampled peak memory (MiB)',result['python_sampled_peak_rss_mib']),('RPC Data Transfer Size (bytes)',result['rpc_request_body_bytes']+result['rpc_response_body_bytes']),('Privacy Budget (Epsilon)',result['epsilon']),('Sensitivity',SENSITIVITY)]
        for i,(k,v) in enumerate(items,1):perf.write(i,0,k);perf.write(i,1,v,prec if isinstance(v,(int,float)) else None)
        for i,(label,st) in enumerate(zip(('Avg Age Variance','Avg Height Variance','Avg Weight Variance','Avg Disch. Wt Variance'),summary),len(items)+1):
            col=xl_col_to_name(15+4*(i-len(items)-1));perf.write(i,0,label+' (MSE)');perf.write_formula(i,1,f'=IF(COUNT(\'Patient Records\'!{col}2:{col}{len(records)+1})=0,"",AVERAGE(\'Patient Records\'!{col}2:{col}{len(records)+1}))',prec,st['mse'])
        j=len(items)+6
        for k,v in [('Trial',result['trial']),('Dataset SHA-256',result['dataset_sha256']),('Source run ID',result['source_run_id']),('Perturbation computation (ms)',result['perturbation_ms']),('Ganache sampled peak RSS (MiB)',result['ganache_sampled_peak_rss_mib']),('New insertions',0)]:perf.write(j,0,k);perf.write(j,1,v);j+=1
        perf.merge_range(j+1,0,j+4,1,WARNING,warn);perf.freeze_panes(1,0)
        sheet.write_row(0,0,HEADERS,hdr);sheet.set_row(0,28);sheet.set_column(0,11,19);sheet.set_column(7,7,48);sheet.set_column(12,27,14,num);sheet.freeze_panes(1,3);sheet.autofilter(0,0,len(records),27)
        for i,row in enumerate(records,1):
            for j,v in enumerate(row[:12]):sheet.write_string(i,j,str(v))
            for j in range(12,28,4):
                x,y,d,sq=row[j:j+4]
                if x is None:continue
                sheet.write_number(i,j,x,num);sheet.write_number(i,j+1,y,num)
                a,b,c=[xl_col_to_name(k) for k in range(j,j+3)]; r=i+1
                sheet.write_formula(i,j+2,f'={a}{r}-{b}{r}',num,d);sheet.write_formula(i,j+3,f'={c}{r}^2',num,sq)
        cols=['attribute']+ATTR_METRICS;extra.write_row(0,0,cols,hdr);extra.set_column('A:A',24);extra.set_column('B:I',21,prec);extra.set_row(0,34);extra.freeze_panes(1,1)
        for i,st in enumerate(summary,1):
            for j,k in enumerate(cols):extra.write(i,j,st[k])
        extra.merge_range(7,0,10,8,WARNING,warn)
