"""BT05-H1: prepare full-period calendar with independent SSE schedule evidence.

Offline only. Does not certify benchmark levels; compares the previously
reviewed pilot overlap, not an independent daily price history.
Run as the collection account for access to raw reference receipts.
"""
from collections import Counter
from datetime import date,timedelta
from pathlib import Path
import argparse,json
from value_screener import bt05_reference_capture as ref

START=date(2020,1,1)
END=date(2025,12,31)
SOURCES={
    2020:"https://big5.sse.com.cn/site/cht/www.sse.com.cn/disclosure/announcement/general/c/c_20191220_4969627.shtml",
    2021:"https://www.sse.com.cn/disclosure/dealinstruc/closed/c/c_20201224_5286951.shtml",
    2022:"https://www.sse.com.cn/disclosure/announcement/general/c/c_20211220_5662606.shtml",
    2023:"https://www.sse.com.cn/disclosure/dealinstruc/closed/c/c_20221227_5714459.shtml",
    2024:"https://www.sse.com.cn/disclosure/announcement/general/c/c_20231226_5733939.shtml",
    2025:"https://www.sse.com.cn/disclosure/announcement/general/c/c_20241223_10767108.shtml",
}
EXTENSION="https://www.sse.com.cn/star/media/news/c/c_20200127_4991583.shtml"
CLOSURES={
    2020:[("01-01","01-01"),("01-24","02-02"),("04-04","04-06"),("05-01","05-05"),("06-25","06-27"),("10-01","10-08")],
    2021:[("01-01","01-03"),("02-11","02-17"),("04-03","04-05"),("05-01","05-05"),("06-12","06-14"),("09-19","09-21"),("10-01","10-07")],
    2022:[("01-01","01-03"),("01-31","02-06"),("04-03","04-05"),("04-30","05-04"),("06-03","06-05"),("09-10","09-12"),("10-01","10-07")],
    2023:[("01-01","01-02"),("01-21","01-27"),("04-05","04-05"),("04-29","05-03"),("06-22","06-24"),("09-29","10-06")],
    2024:[("01-01","01-01"),("02-09","02-17"),("04-04","04-06"),("05-01","05-05"),("06-10","06-10"),("09-15","09-17"),("10-01","10-07")],
    2025:[("01-01","01-01"),("01-28","02-04"),("04-04","04-06"),("05-01","05-05"),("05-31","06-02"),("10-01","10-08")],
}
def scheduled():
    closures=[(date.fromisoformat(f"{y}-{lo}"),date.fromisoformat(f"{y}-{hi}"))
              for y,spans in CLOSURES.items() for lo,hi in spans]
    return [d.isoformat() for d in ref.dates(START,END)
            if d.weekday()<5 and not any(lo<=d<=hi for lo,hi in closures)]

def prepare(archive,candidate,pilot):
    h=ref.sha256(candidate)
    doc=ref.json_file(candidate)
    if doc!=ref.build(archive,START,END,ref.INDEXES) or ref.sha256(candidate)!=h:
        raise ValueError("Full reference candidate differs from raw receipts")
    expected=scheduled()
    if doc["sessions"]!=expected:
        raise ValueError("Exchange scheduled session disagreement: "+str({
            "extra":sorted(set(doc["sessions"])-set(expected)),
            "missing":sorted(set(expected)-set(doc["sessions"]))}))
    cal=ref.json_file(pilot/"calendar.json")
    if cal.get("status")!="OPERATOR_REVIEWED_CALENDAR_NOT_CERTIFIED":
        raise ValueError("Missing reviewed pilot calendar")
    lo,hi=cal["from"],cal["to"]
    overlap=[d for d in expected if lo<=d<=hi]
    if not overlap or overlap!=cal["sessions"]:
        raise ValueError("Pilot overlap mismatch")
    pilot_hashes={"calendar":ref.sha256(pilot/"calendar.json")}
    for code in ref.INDEXES:
        path=pilot/f"benchmark-{code}.json"
        old=ref.json_file(path)
        if old.get("status")!="OPERATOR_REVIEWED_BENCHMARK_NOT_CERTIFIED" or old.get("code")!=code:
            raise ValueError("Missing reviewed pilot benchmark")
        if [r for r in doc["indexes"][code] if lo<=r["date"]<=hi]!=old["levels"]:
            raise ValueError("Pilot index overlap differs: "+code)
        pilot_hashes[code]=ref.sha256(path)
    return {"status":"BT05_H1_REFERENCE_PREPARED_NOT_CERTIFIED",
            "candidate_sha256":h,"reference":doc,
            "calendar_sources":list(SOURCES.values())+[EXTENSION],
            "pilot_hashes":pilot_hashes,"pilot_overlap_sessions":len(overlap),
            "year_counts":dict(Counter(d[:4] for d in expected)),
            "limitations":["scheduled_SSE_sessions_not_all_unscheduled_closures",
                           "provider_index_levels_not_independently_verified_outside_pilot",
                           "pilot_overlap_is_not_full_independent_price_verification",
                           "price_index_not_total_return"]}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("archive","candidate","pilot"):
        p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    print(json.dumps(prepare(a.archive,a.candidate,a.pilot),ensure_ascii=False))

if __name__=="__main__":main()
