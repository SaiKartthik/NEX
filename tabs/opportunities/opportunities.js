'use strict';
// Stream historical analysis progress and manage the browser-local decision worksheet.
const oEl = id => document.getElementById(id);
const oMoney = n => '₹' + new Intl.NumberFormat('en-IN',{maximumFractionDigits:2}).format(n);
let opportunitySettings;
let coverageRevision = 0;
function oNotice(text, error=false) {
  const notice = oEl('opportunities-notice');
  notice.textContent = formatDateText(text);
  notice.hidden = !text;
  notice.classList.toggle('stale', error);
}

function showOpportunityCoverage(status) {
  coverageRevision++;
  renderHistoryStatus(oEl('opportunities-history-status'), status);
  const trigger = oEl('opportunities-coverage-trigger');
  if (!trigger) return;
  const state = historyCoverageState(status);
  const label = 'NSE history ' + state;
  trigger.dataset.coverage = state;
  trigger.title = label;
  trigger.setAttribute('aria-label', label + '. Open history coverage.');
}
async function loadOpportunities() {
  const button=oEl('opportunities-refresh');
  if (button.disabled) return;
  const input=oEl('opportunities-date');
  const date=parseDisplayDate(input.value);
  if (!date) return oNotice('Enter a valid date in DD-MM-YYYY format.',true);
  const daysInput=oEl('opportunities-days');
  const periodInput=oEl('opportunities-period');
  const period=periodInput.value;
  const days=Number(daysInput.value);
  if (period==='sessions' && (!Number.isInteger(days) || days<2 || days>opportunitySettings.maxDays)) {
    return oNotice(`Enter a whole number of trading days from 2 to ${opportunitySettings.maxDays}.`,true);
  }
  const capInput=oEl('opportunities-market-cap');
  const cap=capInput.valueAsNumber;
  if (!Number.isFinite(cap) || cap<0) return oNotice('Enter a non-negative market cap in ₹ crore.',true);
  const query=new URLSearchParams({date,period,minMarketCap:cap,progress:1});
  if (period==='sessions') query.set('days', days);
  const path='/api/opportunities?'+query;
  oEl('opportunities-refresh').disabled=true;
  input.disabled=true;
  periodInput.disabled=true;
  daysInput.disabled=true;
  capInput.disabled=true;
  oEl('opportunities-results').hidden=true;
  oEl('opportunities-sectors').hidden=true;
  oEl('opportunities-history').textContent='Checking the latest available NSE report for this date.';
  showOpportunityProgress({phase:'checking',message:'Checking saved files…'});
  try {
    const updated=await readOpportunities(path);
    if (updated.requestedDate!==date || updated.period!==period ||
        (period==='sessions' && updated.requiredSessions!==days) || updated.minMarketCap!==cap) {
      throw Error('The running NEX server uses an older analysis API. Stop that server, restart NEX, then reload this page.');
    }
    renderOpportunities(updated);
    return updated;
  } catch(error){
    oEl('opportunities-history').textContent='No results for this analysis.';
    oNotice(error.message,true);
    return null;
  }
  finally {
    oEl('opportunities-progress').hidden=true;
    button.disabled=false;
    input.disabled=false;
    periodInput.disabled=false;
    syncOpportunityPeriod();
    capInput.disabled=false;
  }
}

function showOpportunityProgress(event) {
  oNotice(event.message);
  const track=oEl('opportunities-progress');
  const hasCount=['downloading','saved'].includes(event.phase) && event.total>0;
  track.hidden=false;
  track.classList.toggle('indeterminate',!hasCount);
  track.firstElementChild.style.width=hasCount ? `${100*event.completed/event.total}%` : '';
}

async function readOpportunities(path) {
  const controller=new AbortController();
  let timeout;
  function waitForProgress() {
    clearTimeout(timeout);
    timeout=setTimeout(()=>controller.abort(),opportunitySettings.progressTimeout*1000);
  }
  waitForProgress();
  try {
    const response=await fetch(path,{signal:controller.signal,cache:'no-store'});
    if(response.status===404) throw Error('This NEX server does not have the Opportunities API. Stop the old server, start NEX again, then reload.');
    if(!response.ok) {
      const data=await response.json();
      throw Error(data.error||'Screen unavailable.');
    }
    if(!response.headers.get('Content-Type')?.includes('application/x-ndjson')) {
      throw Error('This NEX server does not support live progress. Stop the old server, start NEX again, then reload.');
    }
    const reader=response.body.getReader();
    const decoder=new TextDecoder();
    let pending='';
    try {
      for (;;) {
        const {value,done}=await reader.read();
        if(done) break;
        waitForProgress();
        pending+=decoder.decode(value,{stream:true});
        const lines=pending.split('\n');
        pending=lines.pop();
        for(const line of lines) {
          if(!line.trim()) continue;
          const event=JSON.parse(line);
          if(event.type==='progress') showOpportunityProgress(event);
          if(event.type==='result') return event.data;
          if(event.type==='error') throw Error(event.message);
        }
      }
      throw Error('The connection ended before the analysis finished. Try again.');
    } finally {
      reader.releaseLock();
    }
  } catch(error) {
    if(error.name==='AbortError') throw Error('NEX stopped sending progress. Try again to reuse the saved reports.');
    throw error;
  } finally {
    clearTimeout(timeout);
  }
}
function renderOpportunities(data) {
    showOpportunityCoverage(data.historyStatus);
    const stocks=data.rows;
    const topSectors=data.sectors.filter(sector=>sector.name!=='Unclassified').slice(0,opportunitySettings.topSectors);
    const requested=`${formatDateText(data.requestedFrom)} to ${formatDateText(data.requestedDate)}`;
    const used=data.fromDate ? `${formatDateText(data.fromDate)} to ${formatDateText(data.asOf)}` : 'unavailable';
    oEl('opportunities-history').textContent=`Requested ${requested} · Used ${used} · ${data.sessions} of ${data.requiredSessions} scheduled sessions · Showing ${stocks.length} of ${data.matches||0} matches`;
    oEl('opportunities-method').textContent=data.method||`This analysis requires ${data.requiredSessions} trading sessions.`;
    oEl('opportunities-results').hidden=false;
    oEl('opportunities-rows').replaceChildren();
    const sectorRows=oEl('opportunities-sector-rows');
    sectorRows.replaceChildren();
    for (const sector of topSectors) {
      const tr=document.createElement('tr');
      for (const value of [sector.name,sector.gainers]) {
        const td=document.createElement('td');
        td.textContent=value;
        tr.append(td);
      }
      const newsCell=document.createElement('td');
      const newsLink=document.createElement('a');
      newsLink.href='#sector-news/sector/'+encodeURIComponent(sector.name);
      newsLink.textContent='Sector news';
      newsLink.setAttribute('aria-label', 'Search news for '+sector.name);
      newsCell.append(newsLink);
      tr.append(newsCell);
      sectorRows.append(tr);
    }
    oEl('opportunities-sectors').hidden=!topSectors.length;
    for(const row of stocks){
      const tr=document.createElement('tr');
      for(const value of [row.symbol,oMoney(row.close),row.change+'%',row.marketCap==null?'Unavailable':oMoney(row.marketCap),row.sector,oMoney(row.avgTurnover)]){const td=document.createElement('td');td.textContent=value;tr.append(td);}
      const td=document.createElement('td');
      const actions=document.createElement('div');
      actions.className='research-actions';
      const link=document.createElement('a');
      link.href='#research/'+encodeURIComponent(row.symbol);
      link.textContent='Research';
      const fill=document.createElement('button');
      fill.type='button';
      fill.className='secondary';
      fill.textContent='Use in worksheet';
      fill.setAttribute('aria-label',`Use ${row.symbol} in worksheet`);
      fill.addEventListener('click',()=>fillWorksheet(row.symbol, readWorksheets()[row.symbol]||{},
        `${row.symbol} reference close: ${oMoney(row.close)} on ${formatDateText(row.asOf)}. Enter your own scenario prices below.`));
      actions.append(link,fill);
      td.append(actions);
      tr.append(td);
      oEl('opportunities-rows').append(tr);
    }
    oEl('opportunities-empty').hidden=stocks.length>0;
    oEl('opportunities-empty').textContent=data.sessions<data.requiredSessions?'More daily reports are needed. Check the download message above.':'No stocks meet the current screen.';
    oNotice(data.warning || '', Boolean(data.warning));
    if (topSectors.length) observeAnalysisEntrance(oEl('opportunities-sectors'));
    if (stocks.length) observeAnalysisEntrance(oEl('opportunities-results'));
}
let settingsRequest;
function syncOpportunityPeriod() {
  const custom=oEl('opportunities-period').value==='sessions';
  oEl('opportunities-days-label').hidden=!custom;
  oEl('opportunities-days').disabled=!custom;
}
function loadOpportunitySettings() {
  if (opportunitySettings || settingsRequest) return;
  settingsRequest = fetch('/api/opportunities/settings', {cache:'no-store'}).then(response=>{
    if (!response.ok) throw Error('Settings unavailable');
    return response.json();
  }).then(settings=>{
    opportunitySettings=settings;
    oEl('opportunities-period').value=settings.period==='sessions'?'sessions':'5y';
    oEl('opportunities-date').value=formatDateText(settings.date);
    oEl('opportunities-days').value=settings.days;
    oEl('opportunities-days').max=settings.maxDays;
    oEl('opportunities-market-cap').value=settings.minMarketCap;
    oEl('opportunities-turnover').textContent=oMoney(settings.minTurnover);
    oEl('opportunities-sector-title').textContent=`Top ${settings.topSectors} sectors by number of gainers`;
    oEl('opportunities-refresh').disabled=false;
    oNotice('');
    syncOpportunityPeriod();
    if (location.hash.split('/')[0] === '#opportunities') loadOpportunities();
  }).catch(()=>oNotice('Analysis settings could not load. Reopen Opportunities to retry.',true))
    .finally(()=>{ settingsRequest = null; });
}
async function openOpportunities() {
  if (location.hash.split('/')[0] !== '#opportunities') return;
  loadOpportunitySettings();
  const revision = ++coverageRevision;
  const status = await fetchHistoryStatus();
  if (revision === coverageRevision) showOpportunityCoverage(status);
}
window.addEventListener('hashchange', openOpportunities);
openOpportunities();
oEl('opportunities-date-form').addEventListener('input', ()=>{
  oEl('opportunities-history').textContent='Select Analyze to run with these settings.';
  oEl('opportunities-results').hidden=true;
  oEl('opportunities-sectors').hidden=true;
});
oEl('opportunities-period').addEventListener('change',syncOpportunityPeriod);
oEl('opportunities-date-form').addEventListener('submit', event=>{
  event.preventDefault();
  loadOpportunities();
});
const worksheetKey='nex-worksheets-v1';
const worksheetFields=['horizon','bear','base','bull','thesis','risk'];
function readWorksheets(){try{return JSON.parse(localStorage.getItem(worksheetKey))||{};}catch{return {};}}
function fillWorksheet(symbol, entry, reference='') {
  const values={symbol,...entry};
  const keys=['symbol',...worksheetFields];
  const replacing=keys.some(key=>{
    const current=oEl('worksheet-'+key).value;
    return current && current!==String(values[key]??'');
  });
  if(replacing && !window.confirm('Replace the current worksheet fields? Saved worksheets will remain available.'))return;
  for(const key of keys)oEl('worksheet-'+key).value=values[key]??'';
  oEl('worksheet-reference').textContent=reference;
  oEl('worksheet-status').textContent='';
  oEl('worksheet-horizon').focus();
}
oEl('worksheet-symbol').addEventListener('input',()=>{oEl('worksheet-reference').textContent='';});
oEl('worksheet-example').addEventListener('click',()=>fillWorksheet('EXAMPLE',{
  horizon:'12 months',bear:'80',base:'110',bull:'130',
  thesis:'Sales are growing. I would check whether margins and cash flow support my estimated value.',
  risk:'I would revisit the idea if margins fall for two quarters or debt rises faster than earnings.'
},'Practice example using a fictional stock and a ₹100 reference price. Replace the example with your own stock and assumptions before saving.'));
function showWorksheets() {
  const list=oEl('worksheet-list');
  list.replaceChildren();
  for (const [symbol,entry] of Object.entries(readWorksheets()).sort()) {
    const article=document.createElement('article');
    const title=document.createElement('h3');
    const body=document.createElement('p');
    const actions=document.createElement('div');
    const open=document.createElement('a');
    const edit=document.createElement('button');
    const remove=document.createElement('button');
    title.textContent=symbol;
    body.textContent=`${entry.horizon} · Bear ${entry.bear||'—'} / Base ${entry.base||'—'} / Bull ${entry.bull||'—'} · ${entry.thesis||'No thesis'} · Risk: ${entry.risk||'Not recorded'}`;
    open.href='#research/'+encodeURIComponent(symbol);
    open.textContent='Research';
    edit.type='button';
    edit.className='secondary';
    edit.textContent='Edit';
    edit.addEventListener('click',()=>fillWorksheet(symbol,entry));
    remove.type='button';
    remove.className='secondary';
    remove.textContent='Delete';
    remove.setAttribute('aria-label',`Delete ${symbol} worksheet`);
    remove.addEventListener('click',()=>{
      if (!window.confirm(`Delete the saved worksheet for ${symbol}?`)) return;
      try {
        const all=readWorksheets();
        delete all[symbol];
        localStorage.setItem(worksheetKey,JSON.stringify(all));
        oEl('worksheet-status').textContent=`Deleted the saved worksheet for ${symbol}. Any open form remains editable.`;
        showWorksheets();
      } catch {
        oEl('worksheet-status').textContent='Could not delete the worksheet because browser storage is unavailable.';
      }
    });
    actions.className='research-actions';
    actions.append(open,edit,remove);
    article.append(title,body,actions);
    list.append(article);
  }
}
oEl('worksheet-form').addEventListener('submit',event=>{
  event.preventDefault();const symbol=oEl('worksheet-symbol').value.trim().toUpperCase();
  if(symbol==='EXAMPLE'){oEl('worksheet-status').textContent='Enter your stock symbol and replace the example assumptions before saving.';return;}
  if(!/^[A-Z0-9&.\-]{1,32}$/.test(symbol)){oEl('worksheet-status').textContent='Enter a valid NSE symbol.';return;}
  const entry={};for(const key of worksheetFields)entry[key]=oEl('worksheet-'+key).value.trim();
  const all=readWorksheets();all[symbol]=entry;
  try{localStorage.setItem(worksheetKey,JSON.stringify(all));oEl('worksheet-status').textContent=`Saved ${symbol} on this device.`;showWorksheets();}catch{oEl('worksheet-status').textContent='Browser storage is unavailable; worksheet was not saved.';}
});
showWorksheets();

function openWorksheetStock() {
  const symbol = stockSymbolFromHash('opportunities');
  if (!symbol) return;
  if (oEl('worksheet-symbol').value.trim().toUpperCase() === symbol) {
    oEl('worksheet-horizon').focus();
    return;
  }
  fillWorksheet(symbol, readWorksheets()[symbol]);
}
window.addEventListener('hashchange', openWorksheetStock);
openWorksheetStock();
