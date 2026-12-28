'use strict';
// Load and render company financials, peer comparisons, and source links.
const rEl=id=>document.getElementById(id);
const rNum=new Intl.NumberFormat('en-IN',{maximumFractionDigits:2});
const rValue=n=>n==null?'Not available':rNum.format(n);
const rPct=n=>n==null?'Not available':rNum.format(n)+'%';
let researchData=null, researchRequest=0;
function rNotice(message,error=false){rEl('research-notice').textContent=formatDateText(message);rEl('research-notice').classList.toggle('error',error);}
function rCell(row,value){const cell=document.createElement('td');cell.textContent=value;row.append(cell);return cell;}
function rRow(id,values){const tr=document.createElement('tr');values.forEach(v=>rCell(tr,v));rEl(id).append(tr);return tr;}
function rLink(label,url){const a=document.createElement('a');a.textContent=label;a.href=url;a.target='_blank';a.rel='noopener';return a;}
function renderResearch(data){
  researchData=data;rEl('research-content').hidden=false;
  rEl('research-name').textContent=data.name;
  rEl('research-chart-link').href='#chart/'+encodeURIComponent(data.symbol);
  rEl('research-news-link').href='#sector-news/'+encodeURIComponent(data.symbol);
  const fetched=formatIstTimestamp(data.fetchedAt);
  rEl('research-provenance').textContent=`${data.symbol} · Source quote: ${formatDateText(data.asOf)||'not supplied'} · Retrieved ${fetched}`;
  rEl('research-source').href=data.source;
  dataStatus('research-notice',data.source,data.fetchedAt,data.warnings?.join(' ')||`Source quote: ${formatDateText(data.asOf)||'date unavailable'}`,Boolean(data.warnings?.length||ageStale(data.fetchedAt)));
  rEl('research-cap').textContent=rValue(data.marketCap);
  rEl('research-basis').textContent=data.financialBasis+' financials · source snapshot';
  rEl('research-score').textContent=data.score.value==null?'Not available':data.score.value+' / 100';
  rEl('research-coverage').textContent=`${data.score.coverage}% input coverage · financial-quality heuristic`;
  rEl('research-industry').textContent=data.industries.at(-1)?.name||'Not supplied';
  rEl('research-broad-industry').textContent=data.industries[0]?.name||'Industry classification unavailable';
  rEl('research-metrics').replaceChildren();
  for(const name of ['Current Price','Stock P/E','ROCE','ROE','Dividend Yield','High / Low']){
    const value=data.metrics[name]||data.metrics[name==='Stock P/E'?'P/E':name];
    const item=document.createElement('article'),label=document.createElement('span'),number=document.createElement('h3');
    label.textContent=name;number.textContent=value?.display||'Not available';item.append(label,number);rEl('research-metrics').append(item);
  }
  const sector=data.sectorPerformance;rEl('research-sector-rows').replaceChildren();
  rEl('research-sector-source').hidden=!sector;
  rEl('research-benchmark-name').textContent=sector?.name||'Sector benchmark';
  if(sector){rEl('research-sector-source').href=sector.source;rEl('research-sector-note').textContent=`${sector.name} · Source quote: ${formatDateText(sector.asOf)||'date unavailable'}. ${sector.sameDate?'Same source quote date.':'Source dates differ; excess returns are not calculated.'} One-year values are source-reported price changes; dividends are excluded.`;rRow('research-sector-rows',['Latest quoted session',rPct(data.dayChange),rPct(sector.dayChange),rValue(sector.dayExcess)]);rRow('research-sector-rows',['1 year',rPct(sector.stockYearChange),rPct(sector.yearChange),rValue(sector.yearExcess)]);}
  else{rEl('research-sector-note').textContent='A matching sector index could not be verified from this company’s public Screener page.';rRow('research-sector-rows',['Latest quoted session',rPct(data.dayChange),'Not available','Not available']);}
  rEl('research-rank-rows').replaceChildren();
  for(const item of data.peerComparison)rRow('research-rank-rows',[item.metric,rPct(item.value),rPct(item.peerMedian),item.rank==null?'Not available':`${item.rank} / ${item.count}`]);
  rEl('research-peer-note').textContent=data.peerNote||'Companies shown in Screener’s peer comparison. This is a displayed sample, not the full sector.';
  rEl('research-peers').replaceChildren();
  for(const peer of data.peers){const tr=document.createElement('tr');const td=rCell(tr,'');td.append(rLink(peer.name+(peer.isTarget?' (selected)':''),peer.url));if(peer.isTarget)tr.className='research-selected';[rValue(peer.price),rValue(peer.marketCap),rValue(peer.pe),rPct(peer.roce),rPct(peer.salesGrowth),rPct(peer.profitGrowth)].forEach(v=>rCell(tr,v));rEl('research-peers').append(tr);}
  if(!data.peers.length)rRow('research-peers',['Peer data not available from the public source.']);
  rEl('research-score-note').textContent=data.score.note.replaceAll('NSE Lens','NEX');
  rEl('research-score-period').textContent=`ROCE and ROE use the source’s top ratios; growth uses 3-year annual CAGR. Debt / equity uses borrowings ÷ (equity capital + reserves), balance-sheet period: ${data.balancePeriod||'unavailable'}. Components are capped at their weights. Financials can cover different periods.`;
  rEl('research-score-rows').replaceChildren();
  for(const component of data.score.components)rRow('research-score-rows',[component.label,component.value==null?'Missing':rValue(component.value)+(component.label==='Debt / equity'?' ×':'%'),component.points==null?'Missing':`${rValue(component.points)} / ${component.weight}`,component.formula]);
  rEl('research-deals').replaceChildren();rEl('research-deals-note').textContent='Load to check the latest NSE disclosed session. Earlier deals require the NSE history link.';
  rEl('research-calls').replaceChildren();
  for(const call of data.calls){const article=document.createElement('article');article.className='research-call';const heading=document.createElement('h3');heading.textContent=formatDateText(call.period);const links=document.createElement('div');links.className='research-actions';for(const [key,label] of [['transcript','Read transcript'],['summary','Screener AI summary'],['presentation','Presentation'],['recording','Recording']])if(call[key])links.append(rLink(label,call[key]));article.append(heading,links);rEl('research-calls').append(article);}
  if(!data.calls.length){const p=document.createElement('p');p.textContent='No public transcript or AI-summary links found in this company’s Concalls section.';p.className='research-padding';rEl('research-calls').append(p);}
  rNotice(data.warnings?.length?data.warnings.join(' '):`Research loaded from Screener.${data.cached?' Saved research is refreshed after 10 minutes; manual refresh is limited to once a minute.':''}`,Boolean(data.warnings?.length));
}
async function loadResearch(symbol,refresh=false){
  const id=++researchRequest;rEl('research-content').hidden=true;rEl('research-choices').replaceChildren();rEl('research-query').value=symbol;rEl('research-submit').disabled=true;rEl('research-refresh').disabled=true;rNotice('Reading Screener company data and sector benchmark…');
  try{const response=await fetch('/api/research?symbol='+encodeURIComponent(symbol)+(refresh?'&refresh=1':''));const data=await response.json();if(id!==researchRequest)return;if(!response.ok)throw Error(data.error||'Company research is unavailable.');renderResearch(data);}
  catch(error){if(id===researchRequest)rNotice(error.message,true);}
  finally{if(id===researchRequest){rEl('research-submit').disabled=false;rEl('research-refresh').disabled=false;}}
}
function researchRoute(){const match=location.hash.match(/^#research\/(.+)$/);if(match){let symbol;try{symbol=decodeURIComponent(match[1]);}catch{return rNotice('Invalid stock symbol in the link.',true);}loadResearch(symbol);}}
async function resolveResearch(event){
  event.preventDefault();const query=rEl('research-query').value.trim();if(!query)return;
  if(/^https?:/i.test(query)){
    try{const url=new URL(query);const match=url.pathname.match(/^\/company\/([A-Za-z0-9&.\-]+)\/(?:consolidated\/)?$/);if(!['screener.in','www.screener.in'].includes(url.hostname)||!match)throw Error();return openResearch(match[1]);}catch{return rNotice('Use a Screener company link such as https://www.screener.in/company/VBL/consolidated/.',true);}
  }
  rEl('research-submit').disabled=true;rEl('research-choices').replaceChildren();rNotice('Finding the company in NSE’s equity directory…');
  try{
    const response=await fetch('/api/stocks/search?q='+encodeURIComponent(query));const data=await response.json();if(!response.ok)throw Error(data.error||'Search is unavailable.');
    const exact=data.results.find(s=>s.symbol.toLowerCase()===query.toLowerCase()||s.name.toLowerCase()===query.toLowerCase());
    if(exact)return openResearch(exact.symbol);if(data.total===1)return openResearch(data.results[0].symbol);
    if(!data.total){rNotice('No NSE company matched that name. Try its symbol or a Screener company link.',true);return;}
    rNotice('Choose the company to research.');for(const stock of data.results){const button=document.createElement('button');button.className='secondary research-choice';button.textContent=`${stock.symbol} · ${stock.name}`;button.addEventListener('click',()=>openResearch(stock.symbol));rEl('research-choices').append(button);}
  }catch(error){rNotice(error.message,true);}finally{rEl('research-submit').disabled=false;}
}
function openResearch(symbol){const hash='#research/'+encodeURIComponent(symbol);if(location.hash===hash)loadResearch(symbol);else location.hash=hash;}
rEl('research-form').addEventListener('submit',resolveResearch);
rEl('research-refresh').addEventListener('click',()=>{if(researchData)loadResearch(researchData.symbol,true);});
rEl('research-deals-load').addEventListener('click',async()=>{
  if(!researchData)return;const symbol=researchData.symbol;rEl('research-deals-load').disabled=true;rEl('research-deals-note').textContent='Checking the latest NSE deals snapshot…';
  try{const response=await fetch('/api/research/deals?symbol='+encodeURIComponent(symbol));const data=await response.json();if(researchData.symbol!==symbol)return;if(!response.ok)throw Error(data.error||'Deals unavailable.');rEl('research-deals').replaceChildren();for(const row of data.rows)rRow('research-deals',[row.kind,formatDateText(row.date)||'Not supplied',row.participant||'Not supplied',row.side||'Not supplied',rValue(row.quantity),rValue(row.price)]);rEl('research-deals-note').textContent=[formatDateText(data.warning),data.asOf?'Session: '+formatDateText(data.asOf)+'.':'',data.available&&!data.rows.length?'No matching disclosures in this session.':'',data.note].filter(Boolean).join(' ');}
  catch(error){rEl('research-deals-note').textContent=error.message;}finally{rEl('research-deals-load').disabled=false;}
});
window.addEventListener('hashchange',researchRoute);researchRoute();
