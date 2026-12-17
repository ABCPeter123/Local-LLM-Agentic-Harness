"""Explicit optional download of a text-only 9B reasoning candidate, no runtime install."""
import argparse
from pathlib import Path
import unified_local_ai as u
from engine import ROOT
REPO='unsloth/Qwen3.5-9B-MTP-GGUF'
FILE='Qwen3.5-9B-Q4_K_M.gguf'
SHA='e8dd94817e95d6c0939102049d068418269978377b13616c4726235e232841fe'

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',type=Path,default=ROOT);p.add_argument('--download',action='store_true');a=p.parse_args()
    if not a.download:p.error('Use --download to authorize the approximately 5.87 GB model download')
    root=a.root.resolve();meta=u.model_metadata(root,REPO,FILE,False)
    if meta['sha256'].lower()!=SHA:raise RuntimeError('Publisher file differs from reviewed SHA256; not downloading')
    model=u.get_model(root,REPO,FILE,False)
    print('Verified reasoning candidate:',model)
    print('Test with: python evaluate_v7.py --larger-only --allow-execute-generated-code --fallback-model "'+str(model)+'" --budget-min 3')
if __name__=='__main__':main()
