import fs from 'node:fs/promises';
import path from 'node:path';
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';
const [manifestPath,outputDir,modulesDir]=process.argv.slice(2);
if(!modulesDir)throw new Error('Usage: build.mjs MANIFEST OUTPUT_DIR NODE_MODULES');
const require=createRequire(path.join(path.dirname(path.resolve(modulesDir)),'__tk_loader.cjs'));
const {Workbook,SpreadsheetFile}=await import(pathToFileURL(require.resolve('@oai/artifact-tool')).href);
const manifest=JSON.parse(await fs.readFile(manifestPath,'utf8'));
const previews=path.join(path.dirname(path.resolve(manifestPath)),'previews');
await fs.mkdir(outputDir,{recursive:true});await fs.mkdir(previews,{recursive:true});
for(const item of manifest){
 const rows=JSON.parse(await fs.readFile(item.data,'utf8'));
 const wb=Workbook.create();const s=wb.worksheets.add('Data');const n=rows.length;
 s.getRange(`A1:E${n}`).values=rows;
 s.getRange(`A1:E${n}`).format.font={name:'Arial',size:12,color:'#000000'};
 s.getRange('A1:E1').format.font.bold=true;
 if(n>1){s.getRange(`A2:A${n}`).setNumberFormat('@');s.getRange(`B2:E${n}`).setNumberFormat('General');}
 s.getRange('A1:A6').format.columnWidth=27;s.getRange('B1:D6').format.columnWidth=22;s.getRange('E1:E6').format.columnWidth=27;
 wb.recalculate();
 if(JSON.stringify(s.getRange(`A1:E${n}`).values)!==JSON.stringify(rows))throw new Error('Value mismatch '+item.name);
 const png=await wb.render({sheetName:'Data',range:`A1:E${Math.min(n,6)}`,scale:1,format:'png'});
 await fs.writeFile(path.join(previews,item.name+'.png'),new Uint8Array(await png.arrayBuffer()));
 await(await SpreadsheetFile.exportXlsx(wb)).save(path.join(outputDir,item.name));
 console.log(JSON.stringify({name:item.name,rows:item.rows,status:'exported'}));
}
