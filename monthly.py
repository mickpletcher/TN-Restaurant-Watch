"""Import a verified set of saved reports and export an Excel monthly workbook.

The discovery source is intentionally separate: a manifest must come from a
verified date/county listing capture, not be fabricated from some detail pages.
"""
import argparse
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from uuid import UUID

from report import parse
from workbook import export

def dates(month):
    first = date.fromisoformat(month + "-01")
    stop = date(first.year + (first.month == 12), first.month % 12 + 1, 1)
    return first, stop

def read_manifest(path, expected_county):
    bundle = json.loads(path.read_text(encoding="utf-8"))
    if bundle.get("county") != expected_county or not isinstance(bundle.get("windows"), list):
        raise ValueError("Source manifest did not establish the expected county and windows")
    permits = {}
    for key, value in bundle["restaurant_permits"].items():
        pid = str(UUID(key))
        if value not in {"verified_restaurant", "excluded", "unverified"}:
            raise ValueError("Invalid restaurant classification")
        permits[pid] = value
    seen, checked, unknown, excluded = {}, {}, set(), set()
    for win in bundle["windows"]:
        start, stop = dates(win["month"])
        key = start.isoformat()
        if key in checked or win.get("complete") is not True:
            raise ValueError("Source must establish complete, nonduplicate listing windows")
        checked[key] = stop.isoformat()
        for source in win["records"]:
            iid = str(UUID(source["inspection_id"]))
            pid = str(UUID(source["permit_id"]))
            if permits.get(pid) != "verified_restaurant":
                (excluded if permits.get(pid) == "excluded" else unknown).add(pid)
                continue
            base = path.parent.resolve()
            input_path = (base / source["html"]).resolve()
            if not input_path.is_relative_to(base):
                raise ValueError("Capture lies outside the manifest directory")
            permit_i, inspect_i, row = parse(input_path.read_text(encoding="utf-8"))
            if (pid, iid) != (permit_i, inspect_i) or not key <= row["date"] < checked[key]:
                raise ValueError("Saved inspection identity or date differs from the listing")
            purpose = row["type"].casefold()
            row.update(permit_id=pid, inspection_id=iid,
                       violations=json.loads(row["violations"]),
                       completed_reinspection=True if purpose in {"follow-up", "reinspection"}
                       else False if purpose in {"routine", "complete", "complaint"} else None)
            if iid in seen and seen[iid] != row:
                raise ValueError("Conflicting captures for the same inspection")
            seen[iid] = row
    return list(seen.values()), checked, len(unknown), len(excluded), permits

SQL_UPSERT_EST = """INSERT INTO establishments
 (permit_id,name,street_address,county,classification)
 VALUES (%s,%s,%s,%s,'verified_restaurant')
 ON DUPLICATE KEY UPDATE name=VALUES(name),street_address=VALUES(street_address),
 county=VALUES(county),classification=VALUES(classification)"""
SQL_UPSERT_INS = """INSERT INTO inspections
 (inspection_id,permit_id,inspection_date,purpose,score,is_completed_reinspection,source_url,checked_at_utc)
 VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
 ON DUPLICATE KEY UPDATE permit_id=VALUES(permit_id),inspection_date=VALUES(inspection_date),
 purpose=VALUES(purpose),score=VALUES(score),is_completed_reinspection=VALUES(is_completed_reinspection),
 source_url=VALUES(source_url),checked_at_utc=VALUES(checked_at_utc)"""
SQL_UPSERT_FINDING = """INSERT INTO findings
 (inspection_id,ordinal,code,description,inspector_note) VALUES (%s,%s,%s,%s,%s)
 ON DUPLICATE KEY UPDATE code=VALUES(code),description=VALUES(description),
 inspector_note=VALUES(inspector_note)"""

def apply_classifications(cursor, classifications, county):
    """Only explicit judgments in this manifest change existing labels."""
    if classifications:
        cursor.executemany(
            "UPDATE establishments SET classification=%s WHERE permit_id=%s AND county=%s",
            [(tag,pid,county) for pid,tag in classifications.items()]
        )

def upsert(cursor, rows, county):
    checked = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
    for row in sorted(rows, key=lambda r: (r["date"], r["inspection_id"])):
        pid, iid = row["permit_id"], row["inspection_id"]
        cursor.execute(SQL_UPSERT_EST, (pid,row["restaurant"],row["address"],county))
        cursor.execute("SELECT permit_id,inspection_date,purpose,score,is_completed_reinspection "
                       "FROM inspections WHERE inspection_id=%s FOR UPDATE", (iid,))
        saved = cursor.fetchone()
        former = (saved[0],saved[1].isoformat(),saved[2],saved[3],
                  None if saved[4] is None else bool(saved[4])) if saved else None
        current = (pid,row["date"],row["type"],row["score"],row["completed_reinspection"])
        cursor.execute(SQL_UPSERT_INS, (iid,*current,row["source"],checked))
        cursor.execute("SELECT ordinal,code,description,inspector_note FROM findings "
                       "WHERE inspection_id=%s ORDER BY ordinal", (iid,))
        prior = cursor.fetchall()
        replacement = [(i,str(v["code"]),v["description"],v.get("inspector_note"))
                       for i,v in enumerate(row["violations"], 1)]
        if former is not None and (former != current or list(prior) != replacement):
            cursor.execute("UPDATE inspections SET failed=NULL,follow_up_required=NULL,"
                           "status_evidence_url=NULL WHERE inspection_id=%s", (iid,))
        if list(prior) != replacement:
            # A revised report can reorder or remove findings. Do not transfer
            # manually verified flags to the wrong issue by reusing ordinals.
            cursor.execute("DELETE FROM findings WHERE inspection_id=%s", (iid,))
            if replacement:
                cursor.executemany(SQL_UPSERT_FINDING, [(iid,*v) for v in replacement])

def history(cursor, county, cutoff):
    cursor.execute("""SELECT i.inspection_id,i.permit_id,e.name,e.street_address,i.inspection_date,
                      i.purpose,i.score,i.is_completed_reinspection,i.failed,i.follow_up_required,
                      i.status_evidence_url,i.source_url
                      FROM inspections i JOIN establishments e USING(permit_id)
                      WHERE e.county=%s AND e.classification='verified_restaurant' AND i.inspection_date<%s
                      ORDER BY i.inspection_date, i.inspection_id""", (county,cutoff))
    raw = cursor.fetchall()
    cursor.execute("""SELECT f.inspection_id,f.code,f.description,f.inspector_note
                      FROM findings f JOIN inspections i USING(inspection_id)
                      JOIN establishments e USING(permit_id)
                      WHERE e.county=%s AND e.classification='verified_restaurant' AND i.inspection_date<%s
                      ORDER BY f.inspection_id,f.ordinal""",(county,cutoff))
    findings = {}
    for iid, code, desc, note in cursor.fetchall():
        findings.setdefault(iid, []).append({"code":code,"description":desc,"inspector_note":note})
    def flag(v):
        return None if v is None else bool(v)
    for iid,pid,name,address,day,kind,score,follow,failed,required,evidence,src in raw:
        v = findings.get(iid,[])
        yield dict(inspection_id=iid,permit_id=pid,restaurant=name,address=address,date=day.isoformat(),
                   type=kind,score=score,violations=v,violation_count=len(v),completed_reinspection=flag(follow),
                   failed=flag(failed),follow_up_required=flag(required),status_evidence_url=evidence,source=src)

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--manifest", required=True, type=Path)
    ap.add_argument("--county", default="Davidson")
    ap.add_argument("--month", required=True, help="Target finished reporting month, YYYY-MM")
    ap.add_argument("--output", required=True, type=Path)
    ap.add_argument("--offline", action="store_true", help="Write a local preview only; do not touch MySQL")
    args = ap.parse_args(argv)
    cn = None
    try:
        month, end = map(date.isoformat, dates(args.month))
        rows, covered, unknown, excluded, classifications = read_manifest(args.manifest,args.county)
        if month not in covered:
            raise ValueError("The requested reporting month was not verified in the manifest")
        if not args.offline:
            import mysql.connector
            cn = mysql.connector.connect(host=os.environ["MYSQL_HOST"],
               user=os.environ["MYSQL_USER"],password=os.environ["MYSQL_PASSWORD"],
               database=os.environ["MYSQL_DATABASE"],connection_timeout=15)
            cn.start_transaction()
            cursor = cn.cursor()
            upsert(cursor,rows,args.county)
            apply_classifications(cursor,classifications,args.county)
            rows = list(history(cursor,args.county,end))
        else:
            rows = [r for r in rows if r["date"] < end]
        with TemporaryDirectory(dir=args.output.parent) as tmp:
            pending = Path(tmp) / "pending.xlsx"
            export(rows,pending,scope=f"{args.county} County, reviewed public restaurants" +
                   (" (offline sample)" if args.offline else ""),
                   monthly_start=month,monthly_stop=end,
                   checked_windows=[(a,b,"Listing captured; restaurant review may be incomplete")
                                    for a,b in sorted(covered.items())],
                   notes=(f"{unknown} permit(s) awaiting classification; {excluded} excluded in this import.",
                          "Historical totals reflect records actually accessible and imported."))
            if cn is not None:
                cn.commit()
            pending.replace(args.output)
        return 0
    except Exception as err:
        if cn is not None:
            cn.rollback()
        print(f"Monthly report incomplete: {err}",file=sys.stderr)
        return 1
    finally:
        if cn is not None:
            cn.close()

if __name__ == "__main__":
    raise SystemExit(main())
