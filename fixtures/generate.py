"""Build tiny fictional fixtures matching the public markup, no real records."""
from pathlib import Path

HERE = Path(__file__).resolve().parent
UUID = "00000000-0000-4000-8000-0000000000"
ROOT = "https://inspections.myhealthdepartment.com/tennessee"

def fake(name, pid, iid, score, items):
    checklist = "".join(
        f'<div class="inspection-line-item-detail"><span class="out-label">{status}</span>'
        f'<div class="text-block-11">{code} {label}</div></div>'
        for code,status,label,note in items
    )
    notes = "<br><br>".join(f"{code}: {note}" for code,status,label,note in items if note)
    return f"""<!doctype html><html><body>
<div class="establishment-main-header-section"><div><h1><a href="{ROOT}/permit/?permitID={UUID}{pid:02}">{name}</a></h1>
<div>{pid} Fictional Avenue, Nashville, TN 37000</div></div></div>
<div class="section---inspection-area"><h1>Food Service Establishment Inspection | Routine</h1>
<p>November 18, 2026 | <a href="{ROOT}/print/?task=getPrintable&amp;path=tennessee&amp;pKey={UUID}{iid:02},{UUID}{iid:02}">View Original Inspection PDF</a></p>
<span class="inspection-score-v2">Score &amp; Grade: <strong>{score}</strong></span></div>
<div class="section"><h5 class="observations-header">Observations &amp; Corrective Actions</h5>
<p class="observations-text">{notes}</p></div>
<div class="inspection-line-item-detail"><span class="in-label">IN</span><span class="compliant">Compliant</span>
<div class="text-block-11">1 Person in charge present</div></div>{checklist}</body></html>
"""

def put(name, text):
    (HERE / name).write_text(text, encoding="utf-8")

if __name__ == "__main__":
    put("repeated.html", fake("Fictional Café",10,40,94,[
        (20,"OUT","Proper cold holding temperatures","Fictional finding A"),
        (20,"OUT","Proper cold holding temperatures","Fictional finding B"),
        (41,"OUT","In-use utensil storage","Fictional finding C"),
        (41,"OUT","In-use utensil storage","Fictional finding D"),
    ]))
    put("clean.html", fake("Fictional Diner",11,41,100,[
        (57,"No","Non-Smoker Protection Act compliance",""),
    ]))
