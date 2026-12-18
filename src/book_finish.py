"""Finalize native source link, verify the exported file with the bundled runtime."""
import sys,json,zipfile,re,os,subprocess
from pathlib import Path
from xml.etree import ElementTree as ET
from openpyxl import load_workbook

def finish(folder):
    folder=Path(folder)
    d=json.loads((folder/'comments.json').read_text(encoding='utf8'))
    rows=d['rows'];i=d['info']
    source='https://www.douyin.com/video/'+i['id']
    assert re.fullmatch('https://www[.]douyin[.]com/video/[0-9]{15,22}',source)
    tmp=folder/'comments.tmp.xlsx'
    dest=folder/'comments.review.xlsx'
    with zipfile.ZipFile(tmp) as src,zipfile.ZipFile(dest,'w',zipfile.ZIP_DEFLATED) as dst:
        for part in src.namelist():
            b=src.read(part)
            if part=='xl/worksheets/sheet5.xml':
                # Fixed source link, before page layout elements per SpreadsheetML.
                marker=b'</x:sheetData>'
                assert marker in b
                b=b.replace(marker,marker+b'<x:hyperlinks><x:hyperlink ref="B5" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:id="rDouyinSource"/></x:hyperlinks>')
            if part=='xl/worksheets/_rels/sheet5.xml.rels':
                b=b.replace(b'</Relationships>',b'<Relationship Id="rDouyinSource" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" Target="'+source.encode('ascii')+b'" TargetMode="External"/></Relationships>')
            dst.writestr(part,b)
    tools=Path.home()/'.codex/plugins/cache/openai-primary-runtime/spreadsheets'
    tool=next((x for x in sorted(tools.glob('*/skills/spreadsheets/container_tools/set_default_font.py'),reverse=True)),None)
    if tool:
        subprocess.run([sys.executable,"-c","import os,sys,runpy;sys.argv=sys.argv[1:];sys.path.insert(0,os.path.dirname(sys.argv[0]));os.fchmod=getattr(os,'fchmod',lambda fd,mode:None);runpy.run_path(sys.argv[0],run_name='__main__')",str(tool),str(dest),'--middle','--print-output','采集概览','--print-output','选题线索','--print-output','高赞评论','--print-output','需求原话','--print-input','评论明细'],check=True,timeout=100,capture_output=True)
    w=load_workbook(dest,data_only=True)
    a,hot,b,feedback,c=w.worksheets
    assert c['B5'].hyperlink.target==source
    assert c.freeze_panes=='C7' and c.tables['PublicComments'].ref=='B6:Q'+str(len(rows)+6)
    assert c.tables['PublicComments'].autoFilter is not None
    assert [a.cell(6,col).value for col in range(2,9)]==[i['unique'],i['primary'],i['replies'],i['texts'],len(rows)-i['texts'],i['author_count'],i['audience']]
    assert sum(b.cell(idx,3).value or 0 for idx in range(7,7+len(d['ideas'])))==i['signals']
    assert sum(a.cell(idx,3).value for idx in range(9,9+len(i['kinds'])))==len(rows)
    assert sum(a.cell(idx,7).value for idx in range(9,14))==i['audience']
    assert all(cell.data_type!='e' for sheet in w for row in sheet for cell in row)
    mapped={c.cell(n,2).value:n for n in range(7,len(rows)+7)}
    assert len(mapped)==len(rows)
    for r in rows:
        ix=mapped[r['no']]
        assert c.cell(ix,4).value==r['likes'] and c.cell(ix,6).value==r['thread'] and c.cell(ix,11).value==r['kind']
        text=c.cell(ix,3).value or ''
        compare=lambda t:t.replace('\r\n','\n').replace('\r','\n')
        if compare(text)!=compare(r['text']) and compare(text)!="'"+compare(r['text']):
            raise ValueError('Text mismatch at '+str(ix))
    for tab,n in [(hot,min(i['positive_likes'],100)),(feedback,i['signals'])]:
        if not n:continue
        assert tab.freeze_panes=='C7'
        for line in range(7,n+7):
            ref=rows[tab.cell(line,2).value-1]
            assert ref['likes']==tab.cell(line,3).value
            if ref['text']:assert compare(tab.cell(line,4).value or '').lstrip("'")==compare(ref['text']).lstrip("'")
    w.close()
    with zipfile.ZipFile(dest) as z:
        assert z.testzip() is None
        assert not ET.fromstring(z.read('xl/worksheets/sheet5.xml')).findall('.//{*}f')
    dest.replace(folder/'comments.xlsx')
    tmp.unlink(missing_ok=True)
    (folder/'comments.tmp.xlsx.inspect.ndjson').unlink(missing_ok=True)
if __name__=='__main__':finish(sys.argv[1])
