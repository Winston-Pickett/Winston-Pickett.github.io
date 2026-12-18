"""Europe worker preflight. Run in a private workspace alongside checkpoint.py.
Usage: python scripts/europe_readiness/handoff.py DATE SNAPSHOT [--out NEW_DIR]
  [--master FULL.docx --short ABBR.docx] [--linkedin ARTICLE.docx --blurb POST.txt]
--out creates reusable V2 table images and a data file before layout.
No uploads, approvals or factual judgments. Never commit private output.
Dependencies: python-docx, Pillow, DejaVu Sans. Run from repository root.
"""
from pathlib import Path
import argparse, json, re, io
from datetime import date
from PIL import Image, ImageDraw, ImageFont
from docx import Document
import checkpoint as cp

def require(ok, detail):
    if not ok:
        raise ValueError(detail)

def tables(a, mode):
    counts = a["counts"]
    yield [["INCIDENTS\n%d" % counts["Incident"],
            "READINESS / STRATEGIC\n%d / %d" % (counts["Readiness"], counts["Strategic"]),
            "DATA QUALITY\n" + ("NC | Limited collection" if mode == "limited-collection" else "Standard collection")]]
    for key, labels, cols, title in [
        ("mechanism_matrix", cp.MECHANISMS, cp.CAUSES, "Primary initiating mechanism"),
        ("severity_matrix", cp.SECTORS, cp.SEVERITIES, "Primary sector")]:
        rows = [[a[key][label][col] for col in cols] for label in labels]
        require(sum(map(sum, rows)) == counts["Incident"], key)
        headers = ["#", title, *cols]
        if key == "mechanism_matrix":
            headers.append("Total")
            rows = [row + [sum(row)] for row in rows]
        yield [headers] + [[f"{i:02}", name, *map(str,row)] for i,(name,row) in
                          enumerate(zip(labels,rows),1)] + [["","TOTAL",*map(str,map(sum,zip(*rows)))]]

def jpeg(mat,kind):
 widths=[[604,604,604],[92,960,133,133,133,133,152],[92,810,142,142,142,142,142,142]][kind];height=[124,49,49][kind]
 im=Image.new('RGB',(sum(widths),height*len(mat)),'white');dr=ImageDraw.Draw(im)
 for i,row in enumerate(mat):
  for j,txt in enumerate(row):
   x=sum(widths[:j]);y=i*height;hdr=i==0 and kind;tot=i==len(mat)-1 and kind
   bg='#15375a' if hdr else '#dce9f1' if tot else '#edf3f7' if i%2==0 else '#ffffff'
   if kind==2 and i and not tot and j>1 and int(txt)>0:bg=['#ab3046','#c07130','#e6c454','#5088b4','#8694a2','#e1e6ed'][j-2]
   fg='white' if hdr or bg in ['#ab3046','#5088b4'] else '#162a3a'
   dr.rectangle((x,y,x+widths[j]-1,y+height-1),fill=bg,outline='#f3f5f7')
   font=ImageFont.truetype('DejaVuSans'+('-Bold' if hdr or tot or not kind else '')+'.ttf',28 if not kind else 26)
   require(all(font.getlength(t)<widths[j]-6 for t in txt.splitlines()),txt)
   dr.multiline_text((x+widths[j]/2,y+height/2),txt,fill=fg,font=font,anchor='mm',align='center')
 b=io.BytesIO();im.save(b,format='JPEG',quality=97);return b.getvalue()

def run(args):
    snap = cp.load_json(args.snapshot)
    day = date.fromisoformat(args.date)
    require(day.isoformat() == snap["edition_date"], "Wrong edition")
    result = cp.validate_snapshot(snap, Path.cwd())
    require(result["integrity_passed"], result["errors"])
    require(result["collection_mode"] in ("limited-collection", "normal"), "Resolve collection blockers before layout")
    reg = cp.load_json(cp.within(Path.cwd(),snap["files"]["register"]["path"]))
    require(reg["public_scope"] == "dated_with_continuing_impacts", "Check continuing impacts")
    a = snap["analysis"]
    dated = {}
    for item in reg["records"]:
        require(bool(item["count_contribution"]) == (item["eligibility"] == "dated"), item["id"])
        if item["count_contribution"]:
            require(0 <= (day-date.fromisoformat(item["date"])).days < 60, item["id"])
            dated[item["id"]] = item
    require(len(dated)==sum(a["counts"].values()), "Duplicate or missing ID")
    mats = list(tables(a,result["collection_mode"]))
    if args.out or args.images:
        images = [jpeg(mat,k) for k,mat in enumerate(mats)]
    if args.out:
        args.out.mkdir(parents=True,exist_ok=False)
        for k, data in enumerate(images):
            (args.out/f"table{k}.jpg").write_bytes(data)
        (args.out/"tables.json").write_text(json.dumps(dict(date=args.date,sha256=snap["dataset_sha256"],tables=mats),indent=2))
    for path in (args.master,args.short):
        if not path:
            continue
        doc = Document(path)
        for k,mat in enumerate(mats):
            actual = [[c.text.strip() for c in r.cells] for r in doc.tables[k].rows]
            if k == 0:
                require(actual[0][:2]==mat[0][:2], "Stale cover counts")
            else:
                require([r[1:] for r in actual]==[r[1:] for r in mat],f"Matrix {k} mismatch")
        if path==args.master:
            pp=doc.paragraphs
            seen=[]
            for i,p in enumerate(pp):
                m=re.match(r"^(\d+)\. (\S+) \|", p.text)
                if not m:
                    continue
                ident=m[2]
                row=dated[ident]
                seen.append(ident)
                group=next(g for g in cp.REGISTERS if len(seen)<=sum(a["counts"][h] for h in cp.REGISTERS[:cp.REGISTERS.index(g)+1]))
                require(int(m[1])==len(seen) and row["primary_register"]==group,ident)
                cells=[x.strip() for x in pp[i+1].text.split("|")]
                expected=[row["date"],row["sector"],row["evidence"].split()[0],row["relevance"].split()[0]]
                if group=="Incident":
                    expected += [row["mechanism"],row["cause_class"].split()[0],row["severity"].split()[0]]
                require(all(any(c==x or c.startswith(x+" ") for c in cells) for x in expected),ident)
            require(len(seen)==len(dated) and set(seen)==set(dated),"Register IDs differ")
    url=f"https://winston-pickett.github.io/european-readiness/{args.date}/"
    if args.linkedin:
        doc=Document(args.linkedin)
        require(not doc._element.xpath(".//w:tbl"),"Native table in article")
        require(len(doc.inline_shapes)>=8,"Missing cover, map or table images")
        if args.images:
            from docx.oxml.ns import qn
            used = [doc.part.related_parts[b.get(qn("r:embed"))].blob for b in doc._element.xpath(".//a:blip") if b.get(qn("r:embed"))]
            require(all(image in used for image in images), "Regenerate LinkedIn count/matrix images")
        links=[doc.part.rels[r].target_ref for r in doc._element.xpath(".//w:hyperlink/@r:id")]
        require(url in links,"Dated reader missing")
    if args.blurb:
        post=args.blurb.read_text(encoding="utf-8").strip()
        require(url in post and len(re.findall(r"#\w+",post.splitlines()[-1]))>=2,"Check dated link and hashtags")
    print(json.dumps(dict(date=args.date,counts=a["counts"],mode=result["collection_mode"],
         checked={key:cp.file_sha(path) for key,path in vars(args).items() if isinstance(path,Path) and key!="out"})))

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("date")
    parser.add_argument("snapshot",type=Path)
    for key in ("out","master","short","linkedin","blurb"):
        parser.add_argument("--"+key,type=Path)
    parser.add_argument("--images",action="store_true",help="Require exact generated table JPEGs in article")
    run(parser.parse_args())
