"""Process sampling and JSON-RPC HTTP body accounting for final protocol."""
import threading,time,os,statistics
import psutil
import requests

class Monitor:
    def __init__(self, pid=None, interval=.05):
        self.procs={'python':psutil.Process()}
        if pid is not None:
            if pid==os.getpid(): raise ValueError('Ganache PID cannot be Python PID')
            self.procs['ganache']=psutil.Process(pid)
        self.interval=interval; self.stop_event=threading.Event(); self.peaks={};self.starts={};self.ends={};self.errors=set()
    def sample(self):
        for name,p in self.procs.items():
            try:self.peaks[name]=max(self.peaks.get(name,0),p.memory_info().rss)
            except psutil.Error:self.errors.add(name)
    def loop(self):
        while not self.stop_event.wait(self.interval):self.sample()
    def __enter__(self):
        self.t0=time.perf_counter()
        for name,p in self.procs.items():
            t=p.cpu_times();self.starts[name]=t.user+t.system
        self.sample();self.thread=threading.Thread(target=self.loop,daemon=True);self.thread.start();return self
    def __exit__(self,*args):
        self.stop_event.set();self.thread.join();self.sample();self.elapsed=time.perf_counter()-self.t0
        for name,p in self.procs.items():
            try:t=p.cpu_times();self.ends[name]=t.user+t.system
            except psutil.Error:self.errors.add(name)
    def metrics(self,prefix=''):
        out={};cores=psutil.cpu_count(logical=True) or 1
        for name in self.procs:
            if name in self.errors:continue
            cpu=max(0,self.ends[name]-self.starts[name]);out.update({prefix+name+'_sampled_peak_rss_mib':self.peaks[name]/2**20,prefix+name+'_cpu_elapsed_ms':cpu*1000,prefix+name+'_cpu_pct_host_capacity':100*cpu/self.elapsed/cores})
        return out

class BodyCounter:
    def __init__(self):self.reset()
    def reset(self):self.req=self.res=self.calls=0
    def hook(self,response,*args,**kwargs):
        body=response.request.body or b''
        if isinstance(body,str):body=body.encode('utf-8')
        self.req+=len(body);self.res+=len(response.content);self.calls+=1
        return response
    def session(self):
        s=requests.Session();s.hooks['response'].append(self.hook);return s
    def metrics(self):return {'rpc_request_body_bytes':self.req,'rpc_response_body_bytes':self.res,'rpc_http_responses':self.calls}
