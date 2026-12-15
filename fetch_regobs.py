import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen

BASE = "https://api.regobs.no/v5"
def request(path, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = Request(BASE + path, data=data, headers={"Content-Type":"application/json", "Accept":"application/json", "User-Agent":"Lyngen-skreddata/1.0"})
    with urlopen(req, timeout=60) as response:
        return json.load(response)

def search(query):
    rows = {}
    offset = 0
    while True:
        page = request("/Search", dict(query, Offset=offset, NumberOfRecords=50))
        if not isinstance(page, list):
            raise ValueError("Unexpected Search response")
        if not page:
            break
        for row in page:
            rid = str(row["RegId"])
            if rid in rows:
                raise ValueError("Duplicate registration during pagination")
            rows[rid] = row
        offset += len(page)
        if offset > 20000:
            raise ValueError("Pagination limit exceeded")
    return rows

def main():
    now = datetime.now(timezone.utc)
    season = datetime(now.year if now.month >= 9 else now.year-1, 9, 1, tzinfo=timezone.utc)
    query = {"SelectedGeoHazards":[10], "SelectedRegions":[3009,3010,3011]}
    old_path = Path("regobs_data.json")
    old = json.loads(old_path.read_text()) if old_path.exists() else {}
    since = datetime.fromisoformat(old["fetched_at"]) if old.get("fetched_at") and old.get("regions")==[3009,3010,3011] else now-timedelta(days=1)
    all_rows = search(dict(query, FromDtObsTime=season.isoformat(), ToDtObsTime=now.isoformat()))
    changed = search(dict(query, FromDtChangeTime=since.isoformat(), ToDtChangeTime=now.isoformat()))
    all_rows.update(changed)
    previous = {str(r["RegId"]):r for r in old.get("observations", [])}
    delta = {k:v for k,v in all_rows.items() if previous.get(k)!=v} if previous else changed
    # Fetch complete records for new/changed registrations, retaining the source JSON.
    details = {str(r["RegId"]):r for r in old.get("details", [])}
    for rid in set(delta) | (set(all_rows)-set(details)):
        details[rid] = request("/Registration/"+rid+"/1")
    control = request("/Registration/473885/1")
    if str(control.get("RegId")) != "473885":
        raise ValueError("Control registration mismatch")
    out = {"source":"NVE Regobs (https://regobs.no)", "region":3010, "regions":[3009,3010,3011], "fetched_at":now.isoformat(), "changes_since":since.isoformat(), "count":len(all_rows), "changed_ids":sorted(delta), "observations":list(all_rows.values()), "details":[v for k,v in details.items() if k in all_rows], "control_473885":control}
    old_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    Path("latest.json").write_text(json.dumps({k:v for k,v in out.items() if k not in ("observations","details")}|{"changed_observations":[details[k] for k in delta]}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Retrieved {len(all_rows)} registrations; {len(delta)} new/updated; control 473885 OK")

    # Rolling report window: observation, registration OR modification time.
    cutoff = now - timedelta(hours=72)
    recent = search(dict(query, FromDtObsTime=cutoff.isoformat(), ToDtObsTime=now.isoformat()))
    recent.update(search(dict(query, FromDtChangeTime=cutoff.isoformat(), ToDtChangeTime=now.isoformat())))
    # Include records newly registered in the window even if the observation is older.
    def in_window(value):
        if not value:
            return False
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return cutoff <= stamp <= now
    for rid, row in all_rows.items():
        if any(in_window(row.get(k)) for k in ("DtObsTime", "DtRegTime", "DtChangeTime")):
            recent[rid] = row
    def compact(value):
        if isinstance(value, list):
            return [compact(v) for v in value]
        if isinstance(value, dict):
            return {k: compact(v) for k, v in value.items()
                    if v is not None and k not in ("UrlFormats", "ExternalReferenceId", "AttachmentMimeType", "Photographer", "Copyright", "IsMainAttachment")}
        return value
    report_rows = []
    for rid in sorted(recent):
        detail = details.get(rid) or request("/Registration/"+rid+"/1")
        if str(detail.get("RegId")) != rid:
            raise ValueError("Report registration mismatch: "+rid)
        row = compact(detail)
        row["DtObsTime"] = detail.get("DtObsTime") or recent[rid].get("DtObsTime")
        row["url"] = "https://regobs.no/registration/"+rid
        report_rows.append(row)
    report = {"source":out["source"], "regions":out["regions"], "fetched_at":now.isoformat(),
              "window_start":cutoff.isoformat(), "window_hours":72, "count":len(report_rows),
              "observations":report_rows}
    Path("report_72h.json").write_text(json.dumps(report, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"72-hour report: {len(report_rows)} registrations")

if __name__ == "__main__":
    main()
