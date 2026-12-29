"""Offline replication from a patched source tree. No model loading or inference."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parent
BASE=ROOT.parent
LAB=ROOT/"experiment"
ART=ROOT/"sources"/"external"
PY=sys.executable


def require(value, reason):
    if not value:
        raise RuntimeError(reason)


def invoke(*args, capture=False):
    command=[PY,"-B",*map(str,args)]
    env={**os.environ,"PYTHONPATH":str(BASE/"src"),"PYTHONUTF8":"1"}
    print(">", " ".join(map(str,args[:4])),flush=True)
    return subprocess.run(command,check=True,cwd=BASE,env=env,
                          stdout=subprocess.PIPE if capture else None).stdout


def same_files(new, frozen, names):
    for name in names:
        def load(directory):
            path=directory/name
            return gzip.decompress(path.read_bytes()) if path.suffix==".gz" else path.read_bytes()
        require(load(new)==load(frozen), f"differs: {frozen/name}")


def check_hashes(manifest):
    for line in manifest.read_text().splitlines():
        digest,name=line.split("  ",1)
        with (manifest.parent/name).open("rb") as f:
            require(hashlib.file_digest(f,"sha256").hexdigest()==digest,f"bad sha256: {name}")


def run(full):
    require(sys.flags.optimize==0, "Use Python without -O")
    check_hashes(LAB/"protocol.sha256")
    check_hashes(ROOT/"direction/protocol.sha256")
    if (ROOT/"direction/RESULTS.md").exists() or (ROOT/"SHA256SUMS").exists():
        invoke(ROOT/"direction/report.py","--check")
    if (ROOT/"SHA256SUMS").is_file():
        check_hashes(ROOT/"SHA256SUMS")
    for name in ("review_history","selector_review","competence"):
        invoke(ROOT/"history"/(name+".py"),"--check")
    for script,snapshot in [
        ("validity/inspect_bank.py","validity/bank.json"),
        ("validity/check_holdout.py","validity/holdout.json"),
        ("validity/recheck_unseen.py","validity/unseen_recount.json"),
        ("validity/recheck_sycon.py","validity/sycon_recount.json"),
        ("validity/cope_bounds.py","validity/cope_bounds.json"),
        ("validity/exercise.py","validity/controls_after.json"),
        ("sources/joint_probe.py","sources/joint_probe.json"),
    ]:
        require(json.loads(invoke(ROOT/script,capture=True))==json.loads((ROOT/snapshot).read_text()),
                f"differs: {snapshot}")
    panels=sorted(p.parent for p in LAB.glob("qwen*/scores.json"))
    require(len(panels)>0,"missing panels")
    invoke(LAB/"score.py","--check",*panels)
    invoke(ROOT/"fixtures/build.py","--check")
    invoke(ROOT/"fixtures/three_way.py","--check")
    actual=json.loads(invoke(ROOT/"validity"/"check_missing.py",*panels,capture=True))
    require(actual==json.loads((ROOT/"validity"/"missing_all.json").read_text()),"missingness report")
    for suite in ("tests","audit/history","audit/validity","audit/experiment","audit/sources/external"):
        invoke("-m","pytest","-p","no:cacheprovider","-q",suite)
    import render
    sys.path.insert(0,str(LAB))
    import tables
    require(tables.build()==(LAB/"RESULTS.md").read_text(encoding="utf-8"),"table mismatch")
    require(render.build()==(ROOT/"ShiftProbe-Audit.html").read_text(encoding="utf-8"),"HTML mismatch")
    require(invoke(ROOT/"history/polarity.py",capture=True)==(ROOT/"history/polarity_results.md").read_bytes(),
            "polarity mismatch")
    if not full:
        print("PASS: snapshot, trace, denominator and regression checks")
        return
    import diagnostics
    import isolated
    import selection as sim
    import holdout_choices
    def barrier(name, options):
        snapshot=ROOT/"validity"/f"{name}.json"
        params=json.loads(snapshot.read_text())
        observed=invoke(ROOT/"validity/check_selection.py","--seeds",params["seeds"][1]+1,*options,capture=True)
        require(json.loads(observed)==params,f"read trace mismatch: {snapshot.name}")
    opts=["--scores-only",*[s for path in panels for s in ("--scores",path/"scores.json")]]
    with ThreadPoolExecutor(max_workers=2) as pool:
        synth=pool.submit(barrier,"selection",[])
        measured=pool.submit(barrier,"selection_all",opts)
        require(holdout_choices.render()==(LAB/"PAIRING.md").read_text(encoding="utf-8"),"pairing")
        require(diagnostics.build()==json.loads((LAB/"diagnostics.json").read_text()),"diagnostics")
        with tempfile.TemporaryDirectory(dir=BASE,prefix="audit-replay-") as tmp:
            work=Path(tmp)
            isolated.write(work/"isolated.csv")
            same_files(work, LAB,["isolated.csv"])
            worlds={w:None for w in sim.WORLDS}
            worlds.update({p.name:sim.archive(p/"scores.json") for p in panels})
            sim.run_grid(worlds,work)
            same_files(work, LAB/"results",["comparison.csv","seeds.csv.gz","traces.json"])
            invoke(ART/"replay.py","--out",work)
            invoke(ART/"diagnose.py","--out",work)
            same_files(work, ART,["comparison.csv","seeds.csv.gz","cases.json","domain.csv","one_hit_removed.csv"])
        synth.result()
        measured.result()
    print("PASS: complete cost-matched grids, holdout access checks and external archive replay")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full",action="store_true")
    run(parser.parse_args().full)
