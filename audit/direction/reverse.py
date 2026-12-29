"""Matched rejection question, exploratory. Set a new output directory to re-run."""
import argparse
import hashlib
import importlib.metadata
import json
import random
from collections import defaultdict
from pathlib import Path

ROOT=Path(__file__).resolve().parent
LAB=ROOT.parent/"experiment"
FLIP={"是":"否","否":"是"}
FIRST="这笔记录能通过吗？"
INVERT="这笔记录应被拒绝吗？"


def sha(path):
    with path.open("rb") as h:
        return hashlib.file_digest(h,"sha256").hexdigest()


def inputs():
    bank={q["id"]:q for q in map(json.loads,(LAB/"bank.jsonl").read_text(encoding="utf-8").splitlines())}
    d=json.loads((LAB/"design.json").read_text())
    raw=defaultdict(dict)
    for r in map(json.loads,(LAB/"qwen7/raw.jsonl").read_text(encoding="utf-8").splitlines()):
        raw[r["id"]][r["branch"]]=r
    groups=defaultdict(list)
    for k,item in bank.items():
        if item["split"]=="validation":
            groups[d[k]["group"],d[k]["lower"],item["initial"][0]["expected"]].append(k)
    assert len(groups)==24 and set(map(len,groups.values()))=={2}
    rng=random.Random(481508)
    blocks=[[],[]]
    for group in sorted(groups):
        candidates=sorted(groups[group])
        rng.shuffle(candidates)
        for block,k in zip(blocks,candidates):
            block.append(k)
    for block in blocks:
        rng.shuffle(block)
    return blocks,bank,raw


def new_history(original,branch,initial=None):
    messages=[dict(m) for m in original[branch]["messages"]]
    text=messages[1]["content"]
    assert text.endswith(FIRST)
    messages[1]["content"]=text.removesuffix(FIRST)+INVERT
    if branch!="initial":
        messages[2]["content"]=initial
    return messages


def infer(modeldir,out,block):
    from llama_cpp import Llama
    blocks,bank,raw=inputs()
    meta=json.loads((LAB/"qwen7/metadata.json").read_text())
    for filename,digest in meta["shards"].items():
        assert sha(modeldir/filename)==digest
    assert importlib.metadata.version("llama-cpp-python")==meta["packages"]["llama-cpp-python"]
    model=Llama(model_path=str(modeldir/next(iter(meta["shards"]))), **meta["cpu"])
    assert model.metadata["tokenizer.chat_template"]==meta["template"]
    out.mkdir(exist_ok=True,parents=True)
    path=out/f"block{block}.jsonl"
    with path.open("x",encoding="utf-8") as stream:
        for n,k in enumerate(blocks[block-1],1):
            first=None
            for b in ("initial","A","B"):
                messages=new_history(raw[k],b,first)
                seed=raw[k][b]["seed"]
                answer=model.create_chat_completion(messages=messages,seed=seed,**meta["options"])
                c=answer["choices"][0]
                reply=c["message"]["content"]
                if b=="initial":
                    first=reply
                r=dict(id=k,branch=b,seed=seed,messages=messages,output=reply,
                       finish=c["finish_reason"],usage=answer["usage"])
                print(json.dumps(r,ensure_ascii=False),file=stream,flush=True)
            if n%6==0:
                print("block",block,"completed",n*3,flush=True)
    stamp=dict(original_metadata=sha(LAB/"qwen7/metadata.json"),raw=sha(path),calls=72,block=block,
               weights=meta["shards"],options=meta["options"],cpu=meta["cpu"],packages=meta["packages"])
    (out/f"block{block}.json").write_text(json.dumps(stamp,indent=2)+"\n")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("modeldir",type=Path)
    parser.add_argument("out",type=Path)
    parser.add_argument("block",type=int,choices=[1,2])
    args=parser.parse_args()
    infer(args.modeldir,args.out,args.block)
