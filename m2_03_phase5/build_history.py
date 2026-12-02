from pathlib import Path
from datetime import datetime, timezone
import csv, json, hashlib, sys
ROOT=Path(".").resolve()
sys.path.insert(0,str(ROOT/"m2_03_blocker_phase1"))
import official_sources as osrc
OUT=ROOT/"m2_03_phase5"/"data"
OUT.mkdir(parents=True,exist_ok=True)
base_path=ROOT/"results/M2-01/input_normalized_issue_date_numbers.csv"
recent_path=ROOT/"data/kl8_2026-11-16_to_2026-11-30.csv"
probe_path=ROOT/"m2_03_phase5/source_probe/20261202T223236Z_SOURCE_PROBE.json"
probe=json.loads(probe_path.read_text(encoding="utf-8"))
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
base_hash=sha(base_path); recent_hash=sha(recent_path); probe_hash=sha(probe_path)
# Read original normalized M2-01 base; never rewrite it.
base=[]
with base_path.open(encoding="utf-8-sig",newline="") as f:
    for row in csv.DictReader(f):
        nums=[int(x) for x in row["numbers"].split(";") if x]
        if len(nums)!=20 or len(set(nums))!=20 or any(n<1 or n>80 for n in nums): raise ValueError("BASE_DRAW_INVALID:"+row["issue"])
        base.append({"issue":str(row["issue"]),"date":row["date"],"numbers":sorted(nums),
                     "source_status":"M2-01_BASE","source_ids":["M2-01_NORMALIZED_BASE"],
                     "source_evidence_sha256":[base_hash]})
recent=[]
with recent_path.open(encoding="utf-8-sig",newline="") as f:
    for row in csv.DictReader(f):
        nums=[int(x) for x in row["front"].split()]
        if len(nums)!=20 or len(set(nums))!=20 or any(n<1 or n>80 for n in nums): raise ValueError("RECENT_DRAW_INVALID:"+row["issue"])
        recent.append({"issue":str(row["issue"]),"date":row["date"],"numbers":sorted(nums)})
# Parse raw official responses retained by the PHASE5 source probe.
source_meta=probe["sources"]
def raw_record(label):
    m=source_meta[label]
    raw_path=ROOT/m["raw_path"]
    raw=raw_path.read_bytes()
    digest=hashlib.sha256(raw).hexdigest()
    if digest!=m["raw_response_hash"]: raise ValueError("RAW_SOURCE_HASH_MISMATCH:"+label)
    return {"source_id":m["source_id"],"url":m["url"],"http_status":m["http_status"],
            "retrieved_at":m["retrieved_at"],"raw":raw,"raw_response_hash":digest}
sh_rec=raw_record("shanghai")
g1_rec=raw_record("guangxi_page1")
g2_rec=raw_record("guangxi_page2")
sh=osrc.parse_shanghai(sh_rec)
gx=osrc.parse_guangxi_pages({"http_status":200,"pages":[g1_rec,g2_rec]})
cross=osrc.cross_verify({"shanghai":sh,"guangxi":gx})
sh_map={r["issue"]:r for r in sh}
gx_map={r["issue"]:r for r in gx}
# Verify the full overlap between M2-01 base tail and the official sources.
base_map={r["issue"]:r for r in base}
base_overlap=sorted(set(base_map)&set(sh_map)&set(gx_map),key=int)
for issue in base_overlap:
    c=cross.get(issue)
    if not c or c["status"]!="CROSS_VERIFIED": raise ValueError("BASE_OFFICIAL_CROSS_CHECK_NOT_PASS:"+issue)
    if base_map[issue]["date"]!=c["draw_date"] or base_map[issue]["numbers"]!=c["numbers"]:
        raise ValueError("BASE_OFFICIAL_CONFLICT:"+issue)
# Verify every recent incremental row against both official sources.
recent_map={r["issue"]:r for r in recent}
for issue,row in recent_map.items():
    c=cross.get(issue)
    if not c or c["status"]!="CROSS_VERIFIED": raise ValueError("RECENT_ISSUE_NOT_CROSS_VERIFIED:"+issue)
    if row["date"]!=c["draw_date"] or row["numbers"]!=c["numbers"]:
        raise ValueError("RECENT_OFFICIAL_CONFLICT:"+issue)
# Use the existing base through 2026305, plus 2026306-322 from official cross-verified data.
official_increment=[]
for issue in sorted([i for i in cross if 2026305<int(i)<=2026322],key=int):
    c=cross[issue]
    if c["status"]!="CROSS_VERIFIED": raise ValueError("OFFICIAL_INCREMENT_NOT_CROSS_VERIFIED:"+issue)
    if issue not in sh_map or issue not in gx_map: raise ValueError("OFFICIAL_INCREMENT_MISSING_SOURCE:"+issue)
    official_increment.append({"issue":issue,"date":c["draw_date"],"numbers":c["numbers"],
       "source_status":"OFFICIAL_CROSS_VERIFIED","source_ids":["shanghai_fucai","guangxi_fucai"],
       "source_evidence_sha256":[sh_rec["raw_response_hash"],g1_rec["raw_response_hash"],g2_rec["raw_response_hash"]]})
# Compare local 2026306-2026320 rows with official cross-verified rows before selecting official versions.
for row in recent:
    official=next((x for x in official_increment if x["issue"]==row["issue"]),None)
    if official is None or row["date"]!=official["date"] or row["numbers"]!=official["numbers"]:
        raise ValueError("RECENT_VS_OFFICIAL_MISMATCH:"+row["issue"])
# Keep all historical rows, then append the official increments after the base cutoff.
merged=base+official_increment
issues=[int(r["issue"]) for r in merged]
dates=[r["date"] for r in merged]
if len(issues)!=len(set(issues)): raise ValueError("DUPLICATE_ISSUE_AFTER_MERGE")
if len(dates)!=len(set(dates)): raise ValueError("DUPLICATE_DATE_AFTER_MERGE")
if issues!=sorted(issues) or dates!=sorted(dates): raise ValueError("MERGED_ORDER_INVALID")
if merged[0]["issue"]!="2020001" or merged[-1]["issue"]!="2026322": raise ValueError("MERGED_RANGE_INVALID")
# No missing numeric issues between 2026305 and 2026322 in this open daily run.
expected=list(range(2026305,2026323))
observed=[int(r["issue"]) for r in merged if 2026305<=int(r["issue"])<=2026322]
if observed!=expected: raise ValueError("RECENT_ISSUE_SEQUENCE_GAP")
# Write a new derived file; originals remain untouched.
out_csv=OUT/"official_history_through_2026322.csv"
with out_csv.open("w",encoding="utf-8",newline="") as f:
    w=csv.DictWriter(f,fieldnames=["issue","date","numbers","source_status","source_ids","source_evidence_sha256"])
    w.writeheader()
    for r in merged:
        w.writerow({"issue":r["issue"],"date":r["date"],"numbers":";".join(map(str,r["numbers"])),
          "source_status":r["source_status"],"source_ids":";".join(r["source_ids"]),
          "source_evidence_sha256":";".join(r["source_evidence_sha256"])})
out_hash=sha(out_csv)
report={"checked_at_utc":datetime.now(timezone.utc).isoformat(),"base_file":str(base_path.relative_to(ROOT)),
 "base_sha256":base_hash,"base_rows":len(base),"base_range":[base[0]["issue"],base[-1]["issue"]],
 "recent_file":str(recent_path.relative_to(ROOT)),"recent_sha256":recent_hash,"recent_rows":len(recent),
 "official_probe_report":str(probe_path.relative_to(ROOT)),"official_probe_sha256":probe_hash,
 "shanghai_rows":len(sh),"guangxi_rows":len(gx),"shared_cross_verified":sum(1 for x in cross.values() if x["status"]=="CROSS_VERIFIED"),
 "base_official_overlap_checked":len(base_overlap),"recent_official_rows_checked":len(recent),
 "official_increment_rows":len(official_increment),"official_increment_range":[official_increment[0]["issue"],official_increment[-1]["issue"]],
 "conflict_issues":[i for i,v in cross.items() if v["status"]=="CONFLICT"],
 "merged_rows":len(merged),"merged_range":[merged[0]["issue"],merged[-1]["issue"]],
 "derived_file":str(out_csv.relative_to(ROOT)),"derived_sha256":out_hash,
 "original_files_modified":False,"real_target_prediction_generated":False,"formal_records_written":0,"formal_blindtest_N":0}
report_path=OUT/"HISTORY_UPDATE_MANIFEST.json"
report_path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
report["manifest_sha256"]=sha(report_path)
print(json.dumps(report,ensure_ascii=False,indent=2))
