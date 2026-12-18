import fs from 'node:fs/promises';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
import {homedir} from 'node:os';
const {Workbook,SpreadsheetFile}=await import(pathToFileURL(path.join(homedir(),'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/@oai/artifact-tool/dist/artifact_tool.mjs')).href);

const dir=process.argv[2];
const {info:m,rows,ideas}=JSON.parse(await fs.readFile(path.join(dir,'comments.json'),'utf8'));
if(!rows.length) throw Error('没有评论可导出');
const wb=Workbook.create();
const review=JSON.parse(await fs.readFile(path.join(dir,'review.json'),'utf8').catch(()=>'{}'));
const [a,hot,b,feedback,c]=['采集概览','高赞评论','选题线索','需求原话','评论明细'].map(n=>wb.worksheets.add(n));
const font='Helvetica Neue', ink='#233B50',accent='#336B87',neutral='#F2F2F2';
const R=(s,ref)=>s.getRange(ref);
const set=(s,ref,v)=>R(s,ref).values=[[v]];
const fx=(s,ref,v)=>R(s,ref).formulas=[[v]];
const line={style:'thin',color:'#AEC7D4'};
const letter=i=>String.fromCharCode(i+66);
const txt=v=>typeof v==='string'&&/^\s*[=+@-]/.test(v)?"'"+v:v;
const h=rows.length+6;
const src=col=>"'评论明细'!$"+col+"$7:$"+col+"$"+h;
function page(s,title,widths,n){
 const end=letter(widths.length-1);
 s.showGridLines=false;
 let base=R(s,'A2:'+end+n);
 base.format.font={name:font,size:10,color:ink};
 base.format.rowHeight=14;
 base.format.verticalAlignment='center';
 R(s,'A2').format.columnWidth=2.83203125;
 widths.forEach((w,i)=>R(s,letter(i)+'2').format.columnWidth=w);
 set(s,'B2',title);set(s,'B3',s.name);
 R(s,'B2:'+end+'2').format.borders={bottom:line};
 R(s,'B2').format.font={name:font,size:14,bold:true,color:ink};
 R(s,'B2').format.rowHeight=24;
 R(s,'B3').format.font={name:font,size:10,color:accent,italic:true};
 R(s,'A2:A'+n).format.font={name:font,size:10,color:'#CEDAE0'};
}
function head(s,r,labels,start=1){
 let range=s.getRangeByIndexes(r-1,start,1,labels.length);
 range.values=[labels];
 range.format.fill=neutral;
 range.format.horizontalAlignment='center';
 range.format.verticalAlignment='center';
 range.format.font={name:font,size:10,bold:true,color:ink};
 if(start===1)set(s,'A'+r,'x');
}
function fit(s,r,str,cap){
 const lines=String(str||'').split(/\r\n?|\n/).reduce((z,x)=>z+Math.max(1,Math.ceil(Array.from(x).reduce((n,k)=>n+(k.charCodeAt(0)<128?0.56:1),0)/cap)),0);
 if(lines>1) R(s,'B'+r).format.rowHeight=Math.min(400,15*lines+3);
}
const keys=Object.keys(m.kinds),bottom=Math.max(20,9+keys.length);
page(a,'抖音评论采集与观众反馈',[27,14,14,15,16,23,15],bottom+20);
set(a,'C3',txt((m.title||'').split('#')[0].trim().slice(0,50)+'　　'+m.finished.slice(0,10)));
page(b,'观众提到的问题与可拍选题',[25,12,14,15,26,45,60],Math.max(9,ideas.length+8));
page(c,'抖音公开评论与楼中楼',[14,74,11,13,12,13,13,12,14,23,23,20,19,25,17,15],h);
set(c,'B5','查看原作');R(c,'B5').format.font={name:font,size:10,underline:'single',color:accent};
set(c,'C5','采集截至 '+m.finished.slice(0,19).replace('T',' ')+'（北京时间）。按评论编号可恢复原顺序。');
R(c,'C5').format.font={name:font,size:10,italic:true,color:accent};
const header=['编号','评论正文','点赞','层级','主楼号','回复对象号','已采回复','身份','匿名代号','互动类型','主要话题','情绪线索','楼内有作者回复','发布时间（北京时间）','附加内容','末轮可见'];
let sorted=[...rows].sort((x,y)=>(y.likes??-1)-(x.likes??-1)||y.responses-x.responses||x.no-y.no);
const matrix=sorted.map(x=>[x.no,txt(x.text||null),x.likes,x.level,x.thread,x.target,x.level==='一级'?x.responses:null,x.role,x.person||null,x.kind,x.topic||null,x.emotion,x.answered?'有':'未见',x.posted?Date.parse(x.posted.replace(' ','T')+'Z')/86400000+25569:null,x.media||null,x.latest?'是':'否']);
R(c,'B6:Q'+h).values=[header,...matrix];
const table=c.tables.add('B6:Q'+h,true,'PublicComments');
table.style='TableStyleLight1';table.showFilterButton=true;table.showBandedRows=false;
head(c,6,header);
const body=R(c,'C7:C'+h);body.format.wrapText=true;
R(c,'O7:O'+h).setNumberFormat('yyyy-mm-dd hh:mm:ss');
for(let col of ['B','D','F','G','H','O'])R(c,col+'7:'+col+h).format.horizontalAlignment='right';
R(c,'D7:D'+h).setNumberFormat('#,##0');
sorted.forEach((r,i)=>fit(c,i+7,r.text,34));
c.freezePanes.freezeRows(6);
c.freezePanes.freezeColumns(2);
head(a,5,['按评论编号去重','一级评论','楼中楼','有正文','无正文','作者发言','观众发言']);
const count=(col,key)=>'=COUNTIF('+src(col)+',"'+key+'")';
for(const [i,f] of ['=COUNT('+src('B')+')',count('E','一级'),count('E','楼中楼'),'=COUNTA('+src('C')+')','=B6-E6',count('I','作者'),count('I','观众')].entries())fx(a,letter(i)+'6',f);
R(a,'B6:H6').setNumberFormat('#,##0');
R(a,'B6:H6').format.font={name:font,size:10,color:accent,bold:true};
R(a,'B6:H6').format.horizontalAlignment='right';
head(a,8,['互动类型','条数','占全部']);
head(a,8,['观众情绪','条数','占观众'],5);
keys.forEach((k,i)=>{
 let n=i+9;set(a,'B'+n,k);fx(a,'C'+n,'=COUNTIF('+src('K')+',B'+n+')');
 fx(a,'D'+n,'=IFERROR(C'+n+'/$B$6,"n.a.")');
});
let feel=['正向表达','负向表达','褒贬并存','受阻或困惑','未见明确情绪'];
feel.forEach((k,i)=>{
 let n=i+9;set(a,'F'+n,k);fx(a,'G'+n,'=COUNTIFS('+src('M')+',F'+n+','+src('I')+',"观众")');
 fx(a,'H'+n,'=IFERROR(G'+n+'/$H$6,"n.a.")');
});
for(let block of ['D9:D'+(8+keys.length),'H9:H13']){R(a,block).setNumberFormat('0.0%');R(a,block).format.horizontalAlignment='right'}
head(a,15,['页面末次计数','观众账号','观众最高赞'],5);
R(a,'F16:H16').values=[[m.page_total,m.viewers,m.maximum_likes]];
R(a,'F16:H16').setNumberFormat('#,##0');
if(review.notes){
 head(a,bottom+1,['建议优先验证']);
 review.notes.forEach((x,i)=>set(a,'B'+(bottom+2+i),txt(x)));
}
const noteStart=bottom+(review.notes?7:1);
head(a,noteStart,['解读样本']);
const notes=[
 '统计对象为网页当时可见的公开评论和回复。页面计数会变动，采集结果不能代表所有观众。',
 m.previous_records?'多次采集按评论编号合并，同一评论保留末次可见的数据。同文不同编号分别计数。':'同一评论只计一次。相同文字由不同评论发布时分别保留。',
 '互动和情绪按文字规则初筛。未见明确情绪包括无正文、口令和不能判断态度的留言。',
 '选题线索按采集时的主要话题汇总。看具体需求时请结合上下文，尤其是没有指出具体步骤的求助。',
 '账号按本视频的匿名代号计数，空缺不计。正文中常见联系方式和提及已遮盖，纯图片保留占位信息。',
 '回复对象号指直接上级，未采到时留空。主楼号用于查看同一条讨论，楼内有作者回复不代表问题已解决。',
 '点赞数只反映采集当时的互动。明细可按点赞、层级、互动类型和主要话题筛选。'
];
notes.forEach((x,i)=>set(a,'B'+(noteStart+1+i),x));
set(b,'B5','仅含观众的资料请求与具体问题或反馈。每条只计一个主要话题，账号数按话题分别去重，示例编号对应评论明细。');
head(b,6,['主要话题','条数','账号数','提问线索','示例编号','选题建议','拍摄方法']);
if(!ideas.length)set(b,'B7','本次没有识别到明确需求。');
else{
 const n=6+ideas.length;
 R(b,'B7:H'+n).values=ideas.map(z=>[z.topic,null,z.people,z.questions,z.examples.join('、'),z.idea,z.method]);
 R(b,'C7:C'+n).formulas=ideas.map((z,i)=>['=COUNTIFS('+src('L')+',B'+(i+7)+','+src('K')+',"资料请求")+COUNTIFS('+src('L')+',B'+(i+7)+','+src('K')+',"具体问题或反馈")']);
 R(b,'G7:H'+n).format.wrapText=true;R(b,'F7:F'+n).format.wrapText=true;
 R(b,'F7:F'+n).format.horizontalAlignment='center';
 ideas.forEach((z,i)=>{fit(b,i+7,z.method,26);if(z.idea.length>=20)R(b,'B'+(7+i)).format.rowHeight=36});
}
function focusSheet(s,title,records,subtitle){
 const end=records.length+6;
 page(s,title,[15,12,67,21,22,19,13,12,13],Math.max(8,end));
 set(s,'B5',subtitle);
 head(s,6,['编号','点赞','观众原话','互动类型','主要话题','情绪线索','层级','主楼号','匿名代号']);
 if(!records.length){set(s,'B7','未找到符合条件的留言。');return}
 R(s,'B7:B'+end).values=records.map(x=>[x.no]);
 const cols=['D','C','K','L','M','E','F','J'];
 R(s,'C7:J'+end).formulas=records.map((r,i)=>cols.map(col=>{
   if(col==='L'&&!r.topic||col==='D'&&r.likes==null||col==='J'&&!r.person)return null;
   if(col==='C'&&!r.text)return '="['+(r.media||'非文字')+']"';
   return '=INDEX('+src(col)+',MATCH($B'+(i+7)+','+src('B')+',0))';
 }));
 R(s,'D7:D'+end).format.wrapText=true;
 R(s,'C7:C'+end).format.font={name:font,size:10,bold:true,color:accent};
 R(s,'C7:C'+end).format.horizontalAlignment='center';
 R(s,'B7:B'+end).format.horizontalAlignment='center';
 R(s,'I7:J'+end).format.horizontalAlignment='center';
 records.forEach((r,i)=>{if(i%2===0)R(s,'B'+(i+7)+':J'+(i+7)).format.fill='#EFF5F7';fit(s,i+7,r.text,31)});
 s.freezePanes.freezeRows(6);s.freezePanes.freezeColumns(2);
}
const liked=sorted.filter(x=>!x.author&&x.likes>0).slice(0,100);
const needs=sorted.filter(x=>['具体问题或反馈','资料请求'].includes(x.kind));
focusSheet(hot,'获得点赞的观众评论',liked,'按采集时的赞数降序，同赞先看回复较多的主楼。仅列至少 1 赞的观众评论，最多 100 条。按主楼号可在评论明细查上下文。');
focusSheet(feedback,'观众的具体问题、反馈和资料请求',needs,'按采集时的赞数降序。同一话题可能包含不同问题，建议结合主楼判断。自动初筛保留原话，不能判断语气的留言单独列示。');
wb.recalculate();
for(const [s,items] of [[hot,liked],[feedback,needs]]) for(const [i,r] of items.entries()){
 if(r.likes!==null&&R(s,'C'+(i+7)).values[0][0]!==r.likes) throw Error('关联行校验失败 '+s.name+' '+i);
}
const expected=[m.unique,m.primary,m.replies,m.texts,m.unique-m.texts,m.author_count,m.audience];
const actual=R(a,'B6:H6').values[0];
if(JSON.stringify(actual)!==JSON.stringify(expected))throw Error('计数核对失败 '+JSON.stringify([actual,expected]));
if(ideas.some((item,i)=>R(b,'C'+(i+7)).values[0][0]!==item.comments))throw Error('话题核对失败');
if(process.env.COMMENT_VERIFY){
 console.log((await wb.inspect({kind:'table',range:'采集概览!B5:H6',include:'values,formulas',tableMaxRows:2,tableMaxCols:7})).ndjson);
 const errors=await wb.inspect({kind:'match',searchTerm:'#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!|#SPILL!|#CALC!',options:{useRegex:true,maxResults:20}});
 console.log(errors.ndjson.slice(0,400));
 for(let [sheet,range] of [[a,'A1:H'+(noteStart+7)],[hot,'A1:J15'],[b,'A1:H'+(6+ideas.length)],[feedback,'A1:J15'],[c,'A1:Q14']]){
   let preview=await wb.render({sheetName:sheet.name,range,scale:1,format:'png'});
   await fs.writeFile(path.join(process.env.COMMENT_VERIFY,sheet.name+'.png'),new Uint8Array(await preview.arrayBuffer()));
 }
}
const book=await SpreadsheetFile.exportXlsx(wb);
await book.save(path.join(dir,'comments.tmp.xlsx'));
