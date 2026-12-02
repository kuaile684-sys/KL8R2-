from pathlib import Path
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import json, hashlib, sys, zipfile
ROOT=Path(".").resolve()
sys.path.insert(0,str(ROOT/"m2_03_blocker_phase1"))
import official_sources as osrc
OUT=ROOT/"m2_03_phase5"/"source_probe"
OUT.mkdir(parents=True,exist_ok=True)
EXPECTED_P2="8e32c1bb2d9819caebf09fa07822c9820fd1f565c472a5e05f030d25f6044808"
p2=ROOT/"inputs/R2-F11-REBUILT-V2.0-P2-2.zip"
p2_sha=hashlib.sha256(p2.read_bytes()).hexdigest()
with zipfile.ZipFile(p2) as zf:
    p2_zip_test=zf.testzip()
assert p2_sha==EXPECTED_P2,(p2_sha,EXPECTED_P2)
assert p2_zip_test is None,p2_zip_test
tag=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
sources={}
def fetch_save(source_id,url,label):
    rec=osrc.fetch_raw(source_id,url,timeout=15)
    item={k:v for k,v in rec.items() if k!="raw"}
    if rec.get("raw") is not None:
        path=OUT/f"{tag}_{label}.html"
        path.write_bytes(rec["raw"])
        item.update({"raw_path":str(path.relative_to(ROOT)),"bytes":len(rec["raw"])})
    sources[label]=item
    return rec
sh=fetch_save("shanghai_fucai","https://www.swlc.net.cn/lottery/kl8.html?limit=50&view=previous","shanghai")
g1=fetch_save("guangxi_fucai","https://www.gxcaipiao.com.cn/notice/list/kl8/1.html","guangxi_page1")
g2=fetch_save("guangxi_fucai","https://www.gxcaipiao.com.cn/notice/list/kl8/2.html","guangxi_page2")
zj=fetch_save("zhejiang_fucai","https://zjflcp.zjol.com.cn/fcweb/index.html","zhejiang_current")
parsed={}
if sh.get("http_status")==200: parsed["shanghai"]=osrc.parse_shanghai(sh)
if g1.get("http_status")==200 and g2.get("http_status")==200:
    parsed["guangxi"]=osrc.parse_guangxi_pages({"http_status":200,"pages":[g1,g2]})
if zj.get("http_status")==200: parsed["zhejiang"]=osrc.parse_zhejiang_current(zj)
for sid,rows in parsed.items(): osrc.validate_history(sorted(rows,key=lambda r:int(r["issue"])))
cross=osrc.cross_verify(parsed)
shared=sorted(set(r["issue"] for r in parsed.get("shanghai",[])) & set(r["issue"] for r in parsed.get("guangxi",[])),key=int)
latest_by_source={sid:max(rows,key=lambda r:int(r["issue"])) for sid,rows in parsed.items() if rows}
latest_issue=max((int(row["issue"]) for row in latest_by_source.values()),default=0)
latest_status=cross.get(str(latest_issue),{}).get("status")
latest_candidates=[r for rows in parsed.values() for r in rows if int(r["issue"])==latest_issue]
report={
 "checked_at_utc":datetime.now(timezone.utc).isoformat(),
 "checked_at_shanghai":datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(),
 "p2":{"sha256":p2_sha,"expected_sha256":EXPECTED_P2,"zip_integrity":"PASS" if p2_zip_test is None else "FAIL"},
 "sources":sources,
 "parsed_rows":{k:len(v) for k,v in parsed.items()},
 "latest_by_source":{k:{"issue":v["issue"],"draw_date":v["draw_date"],"numbers":v["numbers"],"source_id":v["source_id"]} for k,v in latest_by_source.items()},
 "shared_shanghai_guangxi_issues":len(shared),
 "latest_issue":str(latest_issue) if latest_issue else None,
 "latest_issue_source_status":latest_status,
 "latest_issue_sources":[r["source_id"] for r in latest_candidates],
 "cross_verified_latest":latest_status=="CROSS_VERIFIED",
 "conflict_issues":[i for i,v in cross.items() if v["status"]=="CONFLICT"],
 "formal_prediction_records_written":0,
 "formal_blindtest_N":0
}
report_path=OUT/f"{tag}_SOURCE_PROBE.json"
report_path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
report["report_path"]=str(report_path.relative_to(ROOT))
report["report_sha256"]=hashlib.sha256(report_path.read_bytes()).hexdigest()
print(json.dumps(report,ensure_ascii=False,indent=2))
