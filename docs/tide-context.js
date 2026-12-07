(() => {
  'use strict';
  const data=window.CIGU_TIDES;
  const year=document.getElementById('cg-year');
  const details=document.getElementById('cg-tide-details');
  if(!data||!year||!details)return;
  const table=document.querySelector('#cg-tide-table tbody');
  const fmt=(n)=>n==null?'—':(n>0?'+':'')+Number(n).toFixed(2)+' m';
  const tableRows=new Map();
  const byYear=new Map(data.rows.map(row=>[row.year,row]));
  for(const row of data.rows){
    const tr=table.insertRow();
    tableRows.set(row.year,tr);
    const header=document.createElement('th');
    header.scope='row';
    header.textContent=row.year;
    tr.append(header);
    for(const value of [fmt(row.eot20_m),fmt(row.tide_vs_2015_m),
      row.gauge_status==='matched'?fmt(row.gauge_minus_model_m):'—'])tr.insertCell().textContent=value;
  }
  function render(){
    const active=Number(year.value);
    const row=byYear.get(active);
    for(const [y,tr] of tableRows){
      if(y===active)tr.setAttribute('aria-current','true');else tr.removeAttribute('aria-current');
    }
    const status=document.getElementById('cg-tide-current');
    status.textContent=row?.eot20_m==null?'No Sentinel-1 acquisition to match.':
      'EOT20: '+fmt(row.eot20_m)+' ('+fmt(row.tide_vs_2015_m)+' vs 2015). '+
      (row.gauge_status==='matched'?'Jiangjun checked.':'No matching gauge record retrieved.');
  }
  year.addEventListener('cg-year-change',render);
  render();
})();
