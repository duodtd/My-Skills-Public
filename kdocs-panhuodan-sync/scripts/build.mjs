import fs from 'node:fs/promises';
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';
const require=createRequire(pathToFileURL(process.argv[2]));
const {Workbook,SpreadsheetFile}=await import(pathToFileURL(require.resolve('@oai/artifact-tool')));
for(let o of JSON.parse(await fs.readFile('books.json','utf8'))){
 const wb=Workbook.create(), s=wb.worksheets.add('TH');
 const range=s.getRange('A1:Q'+o.values.length);
 range.values=o.values;
 for(let m of o.merges)s.getRange(m).merge();
 s.freezePanes.freezeRows(2);
 range.format.rowHeight=60;
 s.getRange('A1:Q1').format.rowHeight=73.75;
 s.getRange('A2:Q2').format.rowHeight=70.7;
 for(let [k,p] of o.pics.entries()){
   const dataUrl='data:image/'+p.type+';base64,'+(await fs.readFile(p.file)).toString('base64');
   s.images.add({dataUrl,anchor:{from:{row:k+2,col:2,rowOffsetPx:Math.floor((80-p.height)/2),colOffsetPx:Math.floor((82-p.width)/2)},extent:{widthPx:p.width,heightPx:p.height}}});
 }
 wb.recalculate();
 const out=await SpreadsheetFile.exportXlsx(wb);
 await out.save(''+o.b+'.draft.xlsx');
 
}
