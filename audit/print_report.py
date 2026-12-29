"""Optional export. Requires installed playwright and Chromium with Chinese fonts."""
import json
import shutil
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parent
SRC=ROOT/"ShiftProbe-Audit.html"
PDF=SRC.with_suffix(".pdf")

def check():
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=shutil.which("chromium"),headless=True)
        page=browser.new_page(viewport={"width":1280,"height":960},offline=True)
        errors=[]
        page.on("pageerror",lambda e: errors.append(str(e)))
        page.set_content(SRC.read_text(encoding="utf-8"))
        page.evaluate("document.fonts.ready")
        assert "qe0ea83bb6ef6" in page.locator("#caseTitle").inner_text()
        if (ROOT/"direction/RESULTS.md").is_file():
            first=json.loads(next(iter((ROOT/"direction/block1.jsonl").read_text().splitlines())))["id"]
            page.select_option("#item",first)
            assert page.locator("#inverse").is_visible() and page.locator("#inverserows tr").count()==3
        page.select_option("#batch","pro")
        assert "time-04" in page.locator("#caseTitle").inner_text()
        assert page.locator("#trace tr").count()==5
        for name in page.locator("#world").evaluate("e=>Array.from(e.options,x=>x.value)"):
            page.select_option("#world",name)
            for mode in ("locked","online"):
                page.select_option("#mode",mode)
                assert page.locator("#grid tr").count()==5
                assert page.locator("#chart circle").count()==15
        page.select_option("#budget","180")
        page.select_option("#pair","1")
        controls=json.loads((ROOT/"experiment"/"diagnostics.json").read_text())
        for name in page.locator("#batch").evaluate("e=>Array.from(e.options,x=>x.value)"):
            page.select_option("#batch",name)
            page.select_option("#filter","hold" if name.startswith("qwen") else "all")
            assert page.locator("#item option").count()==(48 if name.startswith("qwen") else 24)
            assert page.locator("#trace tr").count()==(7 if name.startswith("qwen") else 5)
            old=page.locator("#item").input_value()
            page.locator("#next").click()
            assert page.locator("#item").input_value()!=old
            if name in controls:
                subset=controls[name]["control"]
                for f,expect in [("bf",len(subset["BF_both_wrong"])),("b",subset["BA"]["left_only"]),
                                 ("a",subset["BA"]["right_only"])]:
                    page.select_option("#filter",f)
                    assert page.locator("#item option").count()==expect,(name,f,expect)
                page.select_option("#filter","all")
        assert not errors,errors
        for width in (375,1280):
            page.set_viewport_size({"width":width,"height":880})
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"),width
        page.emulate_media(media="print")
        gaps=page.evaluate("""Array.from(document.querySelectorAll('.sheet'),s=>{
            const f=s.querySelector('footer');
            return [f.getBoundingClientRect().top - f.previousElementSibling.getBoundingClientRect().bottom,
            Math.max(0,...[...s.querySelectorAll('table')].map(t=>t.scrollWidth-t.parentElement.clientWidth))];
        })""")
        print("PDF footer gaps & excess table width (CSS px)",gaps)
        page.pdf(path=str(PDF),print_background=True,prefer_css_page_size=True,tagged=True)
        browser.close()
        assert min(x[0] for x in gaps)>4 and max(x[1] for x in gaps)<2

if __name__=="__main__":
    check()
