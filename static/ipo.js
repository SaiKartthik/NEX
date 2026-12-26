'use strict';
let ipoSnapshot = null, ipoTab = 'current', ipoLoading = false;
const ipoEl = id => document.getElementById(id);
function ipoNotice(text, error=false) { ipoEl('ipo-notice').textContent=text;ipoEl('ipo-notice').classList.toggle('error',error); }
function ipoDate(date) { return date ? new Intl.DateTimeFormat('en-IN',{day:'numeric',month:'short',year:'numeric',timeZone:'Asia/Kolkata'}).format(new Date(date+'T00:00:00+05:30')) : 'Not announced'; }
function ipoIssueSize(value) {
  if(value==null || value==='') return 'Not supplied';
  const raw=String(value).replaceAll(',','').trim();
  return /^\d+(\.\d+)?$/.test(raw) ? new Intl.NumberFormat('en-IN',{maximumFractionDigits:2}).format(Number(raw)) : String(value);
}
function renderIpos() {
  const data=ipoSnapshot;
  for(const kind of ['current','upcoming','pending']) ipoEl('ipo-count-'+kind).textContent=data?.available ? (data[kind]||[]).length : '—';
  const query=ipoEl('ipo-search').value.trim().toLowerCase();
  const rows=(data?.[ipoTab]||[]).filter(r=>(r.name+' '+(r.symbol||'')).toLowerCase().includes(query));
  ipoEl('ipo-rows').replaceChildren();
  for(const row of rows){ const tr=document.createElement('tr');
    for(const [i,value] of [row.name,row.status,ipoDate(row.start),ipoDate(row.end),row.priceBand||'Not supplied',ipoIssueSize(row.issueSize),row.securityType||'Not supplied',row.lotSize||'Not supplied'].entries()){
      const td=document.createElement('td');
      if(i===0){const a=document.createElement('a');a.textContent=value;a.href=row.url;a.target='_blank';a.rel='noopener';a.className='symbol';td.append(a);const sub=document.createElement('span');sub.className='series';sub.textContent=[row.symbol,row.description].filter(Boolean).join(' · ');td.append(sub);}
      else {td.textContent=value;if(i===1)td.className=row.status==='Current'?'positive':'';}
      tr.append(td);
    }ipoEl('ipo-rows').append(tr);
  }
  ipoEl('ipo-empty').hidden=rows.length>0;
  ipoEl('ipo-empty').textContent=!data?.available?'IPO data is unavailable. Refresh or import the NSE CSV below.':query?'No IPOs match your search.':ipoTab==='pending'?'No issues with unconfirmed dates in this snapshot.':`No ${ipoTab} IPOs in the available snapshot.`;
  ipoEl('ipo-updated').textContent=data?.fetchedAt ? `${data.imported?'CSV imported':'Data retrieved'}: ${new Intl.DateTimeFormat('en-IN',{dateStyle:'medium',timeStyle:'short',timeZone:'Asia/Kolkata'}).format(new Date(data.fetchedAt))} IST` : 'No successful retrieval yet';
  dataStatus('ipo-notice','https://www.nseindia.in/market-data/all-upcoming-issues-ipo',data?.fetchedAt,data?.warnings?.join(' ')|| (data?.imported?'Imported CSV; updates require a new import':'Current and upcoming issue feeds'),Boolean(data?.warnings?.length||data?.imported||data?.fetchedAt&&ageStale(data.fetchedAt)));
  ipoEl('ipo-date').textContent=data?.tradingDate?`Status as of ${ipoDate(data.tradingDate)} · IST`:'Dates use Indian Standard Time';
  ipoEl('ipo-result-count').textContent=`${rows.length} issues shown`;
  if(data)ipoNotice(data.warnings?.length?data.warnings.join(' ')+' You can import the NSE CSV below.':data.imported?'NSE CSV imported. Issue status is based on its opening and closing dates.':`NSE snapshot loaded.${data.cached?' Refresh is limited to once a minute.':''}`,Boolean(data.warnings?.length));
}
async function loadIpos(){
  if(ipoLoading)return;ipoLoading=true;ipoEl('ipo-refresh').disabled=true;ipoNotice('Fetching current and upcoming IPOs from NSE…');
  try{const response=await fetch('/api/ipos');if(response.status===404)throw Error('The running server needs an update. Restart NEX using start.bat, then reload this page.');const data=await response.json();if(!response.ok)throw Error(data.error||'IPO feed unavailable.');const firstLoad=!ipoSnapshot;ipoSnapshot=data;if(firstLoad&&!data.current?.length&&data.upcoming?.length)document.querySelector('[data-ipo-tab="upcoming"]').click();renderIpos();if(data.warnings?.length)ipoEl('ipo-import-panel').open=true;}
  catch(e){renderIpos();ipoNotice(e.message,true);}
  finally{ipoLoading=false;ipoEl('ipo-refresh').disabled=false;}
}
function showDeck(){const deck=location.hash==='#ipos'?'ipos':location.hash.startsWith('#research')?'research':'market';ipoEl('market-deck').hidden=deck!=='market';ipoEl('ipo-deck').hidden=deck!=='ipos';if(ipoEl('research-deck'))ipoEl('research-deck').hidden=deck!=='research';document.querySelectorAll('[data-deck]').forEach(a=>{a.classList.toggle('selected',a.dataset.deck===deck);if(a.classList.contains('selected'))a.setAttribute('aria-current','page');else a.removeAttribute('aria-current');});document.title=deck==='ipos'?'NEX · IPO watch':deck==='research'?'NEX · Stock research':'NEX · Market leaders';if(deck==='ipos'&&!ipoSnapshot&&!ipoLoading)loadIpos();}
window.addEventListener('hashchange',showDeck);
ipoEl('ipo-refresh').addEventListener('click',loadIpos);
ipoEl('ipo-search').addEventListener('input',renderIpos);
document.querySelectorAll('[data-ipo-tab]').forEach(button=>button.addEventListener('click',()=>{ipoTab=button.dataset.ipoTab;document.querySelectorAll('[data-ipo-tab]').forEach(b=>{b.classList.toggle('active',b===button);b.setAttribute('aria-pressed',String(b===button));});renderIpos();}));
ipoEl('ipo-import').addEventListener('click',async()=>{const file=ipoEl('ipo-file').files[0];if(!file)return ipoNotice('Choose the IPO CSV downloaded from NSE.',true);if(file.size>1500000)return ipoNotice('Choose a CSV smaller than 1.5 MB.',true);ipoEl('ipo-import').disabled=true;try{const response=await fetch('/api/import-ipos',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({csv:await file.text()})});const data=await response.json();if(!response.ok)throw Error(data.error||'Import failed.');ipoSnapshot=data;renderIpos();}catch(e){ipoNotice(e.message,true);}finally{ipoEl('ipo-import').disabled=false;}});
showDeck();
