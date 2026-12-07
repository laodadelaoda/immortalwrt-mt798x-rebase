#!/usr/bin/env python3
"""Collect detailed N60 Pro patch-context evidence; diagnostic-only."""
import argparse, difflib, json, re, shutil
from pathlib import Path

APPLY=re.compile(r"^\s*Applying(?: patch)?\s+(.+?)(?:\s+using\s+[^:]+:)?\s*$",re.I)
LOCK=re.compile(r"^\s*LOCK APPLY PATCH:\s*(\S+)")
FILE=re.compile(r"^\s*(?:patching|checking) file (.+?)\s*$",re.I)
OK=re.compile(r"^\s*Hunk #(\d+) succeeded at (\d+)(?: with fuzz (\d+))?(?: \(offset (-?\d+) lines?\))?\.",re.I)
FAIL=re.compile(r"^\s*Hunk #(\d+) FAILED at (\d+)",re.I)
REJ=re.compile(r"saving rejects to file (.+)$",re.I)

def candidates(repo,rel):
 rel=rel.removeprefix("./").replace("\\","/")
 out=[]
 for rn in ("build_dir","staging_dir"):
  root=repo/rn
  if not root.exists(): continue
  direct=root/rel
  if direct.is_file(): out.append(direct.resolve()); continue
  try: out.extend(p.resolve() for p in root.rglob(Path(rel).name) if p.is_file() and (str(p).replace("\\","/").endswith("/"+rel) or p.name==Path(rel).name))
  except OSError: pass
 return list(dict.fromkeys(out))[:20]

def window(path,line,radius=18):
 try: lines=path.read_text(errors="replace").splitlines()
 except OSError: return None
 if not lines: return None
 at=max(1,min(line,len(lines))); lo=max(1,at-radius); hi=min(len(lines),at+radius)
 return {"start_line":lo,"end_line":hi,"text":"\n".join(f"{n:6d}: {lines[n-1]}" for n in range(lo,hi+1))}

def reject_hunks(path):
 lines=path.read_text(errors="replace").splitlines(); target=None; out=[]; i=0
 while i<len(lines):
  if lines[i].startswith("--- ") and i+1<len(lines) and lines[i+1].startswith("+++ "):
   target=lines[i+1][4:].split("\t",1)[0].removeprefix("b/"); i+=2; continue
  m=re.match(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@",lines[i])
  if not m: i+=1; continue
  old=int(m.group(1)); body=[]; i+=1
  while i<len(lines) and not lines[i].startswith(("@@ ","--- ")):
   if lines[i].startswith((" ","-","+","\\")): body.append(lines[i])
   i+=1
  out.append({"target":target,"old_start":old,"expected":[x[1:] for x in body if x.startswith((" ","-"))]})
 return out

def closest(path,expected,old):
 try: actual=path.read_text(errors="replace").splitlines()
 except OSError: return []
 width=max(1,min(len(expected),80)); center=max(0,min(old-1,len(actual)-1)); lo=max(0,center-100); hi=min(len(actual),center+101); ranked=[]
 for start in range(lo,hi):
  chunk=actual[start:start+width]; score=difflib.SequenceMatcher(a=expected[:width],b=chunk,autojunk=False).ratio()
  if score: ranked.append((score,start,chunk))
 ranked.sort(reverse=True)
 return [{"score":round(s,4),"start_line":n+1,"text":"\n".join(f"{n+j+1:6d}: {v}" for j,v in enumerate(c))} for s,n,c in ranked[:3]]

def main():
 ap=argparse.ArgumentParser(); ap.add_argument("--log",type=Path,default=Path("build.log")); ap.add_argument("--repo",type=Path,default=Path(".")); ap.add_argument("--out-dir",type=Path,default=Path("patch-context-diagnostics")); ap.add_argument("--build-exit-file",type=Path,default=Path("build.exit")); a=ap.parse_args()
 repo=a.repo.resolve(); out=a.out_dir.resolve(); out.mkdir(parents=True,exist_ok=True)
 log=a.log.read_text(errors="replace").splitlines() if a.log.exists() else []
 try: exit_code=int(a.build_exit_file.read_text().strip())
 except (OSError,ValueError): exit_code=None
 apps=[]; cur=None
 for no,line in enumerate(log,1):
  m=APPLY.match(line); lm=LOCK.match(line)
  if m or lm:
   cur={"patch":(m.group(1).strip().strip("'\"") if m else lm.group(1)),"source":"quilt" if m else "vendor-lock","start_line":no,"files":[],"hunks":[],"reject_paths":[]}; apps.append(cur); continue
  if cur is None: continue
  fm=FILE.match(line)
  if fm and fm.group(1) not in cur["files"]: cur["files"].append(fm.group(1))
  hm=OK.match(line)
  if hm: cur["hunks"].append({"hunk":int(hm.group(1)),"status":"APPLIED","line":int(hm.group(2)),"fuzz":int(hm.group(3) or 0),"offset":int(hm.group(4) or 0),"log_line":no})
  hm=FAIL.match(line)
  if hm: cur["hunks"].append({"hunk":int(hm.group(1)),"status":"FAILED","expected_line":int(hm.group(2)),"log_line":no})
  rm=REJ.search(line)
  if rm:
   p=Path(rm.group(1).strip().strip("'\"")); cur["reject_paths"].append(str(p if p.is_absolute() else repo/p))
 rej=set()
 for app in apps: rej.update(Path(p).resolve() for p in app["reject_paths"] if Path(p).is_file())
 for rn in ("build_dir","target","package"):
  root=repo/rn
  if root.exists():
   try: rej.update(p.resolve() for p in root.rglob("*.rej") if p.is_file())
   except OSError: pass
 rejected=[]; preserved=[]
 for idx,path in enumerate(sorted(rej),1):
  dest=out/"rejects"/f"{idx:03d}-{path.name}"; dest.parent.mkdir(parents=True,exist_ok=True); shutil.copy2(path,dest); preserved.append(str(dest))
  for hn,h in enumerate(reject_hunks(path),1):
   src=candidates(repo,h["target"]) if h["target"] else []
   h.update({"reject_file":str(path),"reject_hunk":hn,"source_candidates":[str(p) for p in src],"closest_current_contexts":closest(src[0],h["expected"],h["old_start"]) if len(src)==1 else [],"note":"Similarity is a diagnostic hint; post-build source is not guaranteed to be the exact preimage."})
   rejected.append(h)
 fuzzctx=[]
 for app in apps:
  for h in app["hunks"]:
   if h["status"]!="APPLIED" or not (h["fuzz"] or h["offset"]): continue
   for rel in app["files"]:
    src=candidates(repo,rel)
    fuzzctx.append({"patch":app["patch"],"source_file":rel,**h,"source_candidates":[str(p) for p in src],"post_build_context":window(src[0],h["line"]) if len(src)==1 else None,"note":"Post-build source window, not an exact preimage."})
 report={"schema_version":1,"build_exit_code":exit_code,"patch_applications_detected":len(apps),"patch_applications":apps,"reject_hunks":rejected,"fuzz_offset_contexts":fuzzctx,"reject_files_preserved":preserved,"limitations":["A failed quilt patch may stop later patches; unattempted patches are not reported as failures.","Later failures may be blocked by an earlier failure; application order is retained to identify this dependency.","Post-build windows for fuzz/offset hunks are not exact preimages.","This program never changes patch order, patch contents, fuzz, offset, or build status."]}
 (out/"patch-context-diagnostics.json").write_text(json.dumps(report,indent=2)+"\n")
 md=["# N60 Pro patch context diagnostics","",f"- Build exit code: {exit_code}",f"- Patch applications: {len(apps)}",f"- Rejected hunks: {len(rejected)}",f"- Fuzz/offset hunks: {len(fuzzctx)}","- Informational only; no patch or acceptance rule is changed.","","## Application order","","| # | Patch | Files | Applied | Failed | Fuzz | Offset |","|---:|---|---|---:|---:|---:|---:|"]
 for n,app in enumerate(apps,1):
  hs=app["hunks"]; md.append(f"| {n} | {app['patch']} | {', '.join(app['files']) or 'not logged'} | {sum(x['status']=='APPLIED' for x in hs)} | {sum(x['status']=='FAILED' for x in hs)} | {sum(x.get('fuzz',0)>0 for x in hs)} | {sum(x.get('offset',0)!=0 for x in hs)} |")
 md+=["","## Rejected hunks: expected versus current source",""]
 for h in rejected:
  md += [f"### {h.get('target') or 'unknown target'} — reject hunk {h['reject_hunk']}",f"- Reject file: {h['reject_file']}",f"- Expected line: {h['old_start']}",f"- Source candidates: {h['source_candidates']}",f"- {h['note']}","","Expected old-side context:"]+["    "+x for x in h["expected"]]
  for n,c in enumerate(h["closest_current_contexts"],1): md += ["",f"Closest current context {n}; similarity {c['score']}:","    "+c["text"].replace("\n","\n    ")]
 md+=["","## Successfully applied fuzz/offset hunks",""]
 for h in fuzzctx:
  md += [f"### {h['patch']} — {h['source_file']} Hunk {h['hunk']}",f"- line={h['line']}; fuzz={h['fuzz']}; offset={h['offset']}",f"- {h['note']}"]
  if h["post_build_context"]: md += ["    "+h["post_build_context"]["text"].replace("\n","\n    ")]
  else: md += [f"- Source candidates: {h['source_candidates']}"]
 md+=["","## Limits",""]+["- "+x for x in report["limitations"]]
 (out/"patch-context-diagnostics.md").write_text("\n".join(md)+"\n")
 print(f"Patch context report: {out}; applications={len(apps)}, rejects={len(rejected)}, fuzz/offset={len(fuzzctx)}")

if __name__=="__main__": main()
