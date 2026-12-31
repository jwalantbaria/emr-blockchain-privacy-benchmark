"""Bind the published workload order to locally prepared inputs and a new chain."""
import argparse,json,hashlib,os
from pathlib import Path
from urllib.parse import urlparse
from web3 import Web3
from csv_inputs import load
ROOT=Path(__file__).resolve().parents[1]
def main():
    p=argparse.ArgumentParser()
    p.add_argument('--data-dir',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--kind',choices=['synthetic','credentialed'],default='synthetic')
    a=p.parse_args()
    out=a.output.resolve()
    if out.is_relative_to(ROOT):p.error('Keep local plans outside the repository.')
    if a.kind=='credentialed':
        if input('Type LOCAL AUTHORIZATION CONFIRMED only after reviewing institutional and dataset requirements: ')!='LOCAL AUTHORIZATION CONFIRMED':p.error('Not confirmed')
    t=json.loads((ROOT/'workload_template.json').read_text());cfg=json.loads((ROOT/'settings.json').read_text())
    rpc=cfg['rpc_url'];u=urlparse(rpc)
    if u.scheme!='http' or u.hostname not in ('127.0.0.1','localhost','::1'):p.error('Local loopback only')
    w=Web3(Web3.HTTPProvider(rpc,request_kwargs={'timeout':5}))
    if not w.is_connected() or w.eth.chain_id!=t['chain_id']:p.error('Use a new loopback chain with chain ID 1337')
    for d in t['datasets']:
        path=a.data_dir/d['filename'];rows,meta=load(d['category'],d['records'],path)
        if a.kind=='synthetic' and d['category']=='personal' and not all(r['uniquepid'].startswith('SYN') for r in rows):p.error('Use the supplied synthetic generator')
        d['sha256']=meta['sha256']
    t.update(dataset_source=a.kind,rpc_url=rpc,genesis=w.eth.get_block(0)['hash'].hex())
    out.parent.mkdir(parents=True,exist_ok=True)
    with out.open('x',encoding='utf-8') as f:json.dump(t,f,indent=2)
    print('Local run plan created. No data or fingerprint was uploaded.')
if __name__=='__main__':main()
