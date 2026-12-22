"""Create blind source-bound crops for the frozen 192-sample P4 evaluation.
No human approval, no modification of official reference CSV.
"""
from __future__ import annotations
import csv,json,collections,io
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
import pymupdf
from .pipeline import ROOT,OUT,GALLERY,REPORT,load,digest,atomic
def main():
    src=ROOT/'data/reports/ocr_acceptance_v1/p4_stratified_ground_truth.csv'
    csv_sha=digest(src)
    with src.open(encoding='utf-8-sig',newline='') as f: samples=list(csv.DictReader(f))
    assert len(samples)==192
    anchors={(r['source_sha256'],r['block_id']):i for i,r in enumerate(samples,1)}
    assert len(anchors)==192
    with (REPORT/'block_comparison.jsonl').open(encoding='utf8') as f:
        rows={}
        for line in f:
            r=json.loads(line);k=(r['source_sha256'],r['block'])
            if k in anchors:rows[k]=r
    assert set(rows)==set(anchors)
    pages={(r['source_sha256'],r['page']):r for r in load(GALLERY/'manifest.json')['pages']}
    out=OUT/'p4_blind_reference';out.mkdir(parents=True,exist_ok=True)
    verified=set();records=[];groups=collections.defaultdict(list)
    for i,s in enumerate(samples,1):
        sha=s['source_sha256'];n=int(s['page']);r=rows[sha,s['block_id']]
        assert r['page']==n and r['original']==s['dataset_text']
        pdf=ROOT/'data/canonical'/('s-'+sha[:32])/'sources/original.pdf'
        if sha not in verified:
            assert digest(pdf)==sha;verified.add(sha)
        m=pages[sha,n]
        assert digest(GALLERY/m['render_path'])==m['render_sha256']
        box=r['box']; rec=dict(sample=i,source_sha256=sha,page=n,grade=int(s['grade']),volume=int(s['volume']),block_id=s['block_id'],human_gold=False)
        if box:
            with pymupdf.open(pdf) as doc:
                pg=doc[n-1];w,h=m['width'],m['height'];x0,y0,x1,y1=box
                clip=pymupdf.Rect(max(0,x0-2)*pg.rect.width/w,max(0,y0-2)*pg.rect.height/h,min(w,x1+2)*pg.rect.width/w,min(h,y1+2)*pg.rect.height/h)&pg.rect
                if not clip.is_empty:
                    pix=pg.get_pixmap(matrix=pymupdf.Matrix(5,5),clip=clip,alpha=False)
                    path=out/f'sample_{i:03}.png';path.write_bytes(pix.tobytes('png'))
                    rec.update(crop=path.name,crop_sha256=digest(path),status='APPROXIMATE_CROP_NEEDS_VISUAL_ALIGNMENT')
        if 'crop' not in rec:rec['status']='MISSING_GEOMETRY_REVIEW_FULL_PAGE'
        records.append(rec);groups[sha].append(rec)
    font=ImageFont.truetype('C:/Windows/Fonts/arial.ttf',24)
    sheets=[]
    for j,(sha,group) in enumerate(groups.items(),1):
        assert len(group)==12
        canvas=Image.new('RGB',(1500,1320),'white');draw=ImageDraw.Draw(canvas)
        for k,r in enumerate(group):
            x=(k%2)*750;y=(k//2)*220
            draw.rectangle((x+5,y+5,x+745,y+215),outline='#b0b0b0',width=2)
            draw.text((x+15,y+10),f"{r['sample']:03} | G{r['grade']} V{r['volume']} P{r['page']}",font=font,fill='black')
            if r.get('crop'):
                with Image.open(out/r['crop']) as im:
                    im=im.convert('RGB');im.thumbnail((710,165),Image.Resampling.LANCZOS)
                    canvas.paste(im,(x+20,y+44))
            else:draw.text((x+20,y+80),'NO GEOMETRY',font=font,fill='black')
        path=out/f'sheet_{j:02}.jpg';canvas.save(path,quality=92)
        sheets.append(dict(path=path.name,sha256=digest(path),samples=[r['sample'] for r in group]))
    assert digest(src)==csv_sha
    atomic(out/'manifest.json',dict(status='BLIND_REVIEW_PREPARED_NOT_GOLD',source_csv_sha256=csv_sha,source_count=len(verified),sample_count=len(records),samples=records,sheets=sheets))
    print('REFERENCE PACK',len(records),'crops',sum('crop' in r for r in records),'sheets',len(sheets),flush=True)
if __name__=='__main__':main()
