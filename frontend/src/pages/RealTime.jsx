import React,{useEffect,useState} from 'react';
import {Link} from 'react-router-dom';
import {Activity,ArrowLeft,RefreshCw} from 'lucide-react';
import {useApp} from '../contexts/AppContext';
import './real-time.css';

const unavailable='Unavailable';
const stamp=v=>v?new Date(v).toLocaleString():unavailable;
const periods={'5':'Last 5 minutes','15':'Last 15 minutes','60':'Last hour',today:'Today',
  '10080':'Last 7 days','43200':'Last 30 days',custom:'Custom date range'};
const total=(rows,key)=>rows.reduce((n,r)=>n+Number(r[key]),0);
const number=n=>Number(n).toLocaleString(undefined,{maximumFractionDigits:2});
const groups=['orders','payments','inventory','products','deliveries','notifications'];

function Chart({title,rows,metric='value',format=number}){
  const [selected,select]=useState(null);
  const max=rows.reduce((n,r)=>Math.max(n,Math.abs(r[metric])),1);
  const label=r=>r.at?stamp(r.at):r.name;
  const current=rows[selected]||rows.at(-1);
  return <section className="panel rt-chart">
    <h3>{title}</h3>
    {!rows.length?<p>No observations in this interval.</p>:<>
      <output>{label(current)} · <b>{format(current[metric])}</b></output>
      <div className="rt-bars">{rows.map((r,i)=><button type="button" key={r.at||r.name}
        title={label(r)+' · '+format(r[metric])} aria-label={label(r)+' · '+format(r[metric])}
        onClick={()=>select(i)} onMouseEnter={()=>select(i)} onFocus={()=>select(i)}
        data-negative={r[metric]<0} aria-pressed={r===current}
        style={{height:Math.max(2,100*Math.abs(r[metric])/max)+'%'}}/>)}</div>
      <small>{label(rows[0])} {rows.length>1 && ' → '+label(rows.at(-1))}</small>
    </>}
  </section>;
}

function Metrics({items}){
  return <div className="rt-metrics">{items.map(([name,value,help])=>
    <section className="panel" title={help} key={name}><small>{name}{help?' ⓘ':''}</small>
      <strong>{value??unavailable}</strong></section>)}</div>;
}

function Report({data:d,currency,connection}){
  const cash=n=>new Intl.NumberFormat(undefined,{style:'currency',currency}).format(n);
  const worker=k=>d.workers.find(w=>w.worker===k);
  const state=w=>!w?unavailable:!w.fresh?'Delayed':w.broker?'Live':'Disconnected';
  const broker=state(d.workers.filter(w=>w.fresh).sort((a,b)=>Date.parse(b.updated)-Date.parse(a.updated))[0]);
  const lag=worker('consumer')?.fresh?worker('consumer').lag:null;
  const q=d.queue;
  const health=connection==='Live' && broker==='Live' && state(worker('publisher'))==='Live' &&
    state(worker('consumer'))==='Live' && lag===0 && !q.pending && !q.failed?'Live':!worker('publisher')?.fresh || !worker('consumer')?.fresh || !worker('consumer').broker || !worker('publisher').broker ? 'Offline' : connection==='Disconnected'?'Disconnected':'Delayed';
  return <>
    <p className="rt-status" data-state={health}><Activity size={16}/>{health} · {q.baseline?'Includes initial snapshot':'Since stream activation'} · {currency} financials</p>
    {!d.series.length && <section className="panel"><h3>No sales or activity in this window</h3><p>Choose a wider range or wait for the first processed event.</p></section>}
    <Metrics items={[
      ['Live Orders',total(d.series,'orders')],['Live Revenue',cash(total(d.series,'revenue')),'Recorded payments minus refunds, including delivery.'],
      ['Orders per Minute',q.opm,'Rolling 60 seconds'],['Payments Received',total(d.series,'payments'),'Number of successful payment postings'],
      ['Confirmed',total(d.series,'confirmed')],['Cancelled',total(d.series,'cancelled')],
      ['Units Sold',d.units,'Delivered orders created in the range, less returns'],
      ['Top Selling Products',d.products.length?'#'+d.products[0].name+' · '+d.products[0].value:'—'],
      ['Delivered Orders',total(d.series,'delivered')],['Events Processed',total(d.processing,'events')],
      ['Event Processing Latency',q.latency==null?null:q.latency+' ms','Average time from database event to consumer insert']
    ]}/>
    <h2>Current operations</h2>
    <Metrics items={[
      ['Pending Payments',total(d.payments.filter(r=>['pending','partial'].includes(r.name)),'value'),'Open or partially paid invoices'],
      ['Low Stock Alerts',d.inventory.low],['Out of Stock Products',d.inventory.empty],
      ['Active Deliveries',total(d.deliveries.filter(r=>!['delivered','failed','returned'].includes(r.name)),'value')]
    ]}/>
    <div className="rt-charts">
      <Chart title="Real-Time Orders" rows={d.series} metric="orders"/>
      <Chart title="Revenue Over Time" rows={d.series} metric="revenue" format={cash}/>
      <Chart title="Sales Trends · payments" rows={d.series} metric="payments"/>
      <Chart title="Top Selling Products · product ID" rows={d.products}/>
      <Chart title="Inventory Changes · net units" rows={d.series} metric="inventory"/>
      <Chart title="Payment Status Distribution" rows={d.payments}/>
      <Chart title="Delivery Status Distribution" rows={d.deliveries}/>
      <Chart title="Events Processed Over Time" rows={d.processing} metric="events"/>
      <Chart title="Kafka Processing Latency · ms" rows={d.processing} metric="latency"/>
    </div>
    <h2>System Health</h2>
    <Metrics items={[
      ['Kafka Broker',broker,'Latest worker metadata probe'],['Producer',state(worker('publisher'))],
      ['Consumer',state(worker('consumer'))],['PostgreSQL','Connected'],['WebSocket',connection],
      ['Consumer Lag',lag,'Uncommitted Kafka offsets across all source partitions'],
      ['Pending Outbox Events',q.pending,'Waiting for Kafka acknowledgement'],['Failed Events',q.failed,'Invalid outgoing contracts'],
      ['Dead Letter Events',q.dead,'Rejected Kafka records by topic, partition and offset'],
      ['Last Processed Event',stamp(q.latest)],['Throughput',q.throughput+' / min','Processed over the last 60 seconds']
    ]}/>
  </>;
}

export default function RealTime({overview=false,lab=false}){
  const {stream,user}=useApp();
  const [filters,set]=useState({window:'60',currency:'EUR',interval:'minute',start:'',end:'',search:'',topic:'',kind:'',status:''});
  const [data,save]=useState(null);
  const latestRevision=React.useRef(stream.revision);
  const reload=React.useRef(null);
  useEffect(()=>{
    latestRevision.current=stream.revision;
    reload.current?.();
  },[stream.revision]);
  const [error,fail]=useState('');
  const [revision,refresh]=useState(0);
  const field=name=>({value:filters[name],onChange:e=>{
    const value=e.target.value;
    set(f=>({...f,[name]:value,...(name==='window'?{interval:['5','15','60'].includes(value)?'minute':value==='today'?'hour':'day'}:{})}));
  }});
  useEffect(()=>{
    save(null);
    fail('');
    let active=true,timer,busy=false;
    const controller=new AbortController();
    async function update(){
      if (busy || !active) return;
      clearTimeout(timer);
      const requested=latestRevision.current;
      busy=true;
      try{
        const {window:w,start,end,...params}=filters;
        const to=w==='custom'?new Date(end):new Date();
        const from=w==='custom'?new Date(start):w==='today'?new Date(new Date().setHours(0,0,0,0)):new Date(+to-Number(w)*60000);
        if(!(to>from)) throw Error('Select a valid start and end time.');
        const query=new URLSearchParams({...params,start:from.toISOString(),end:to.toISOString()});
        const signal=AbortSignal.any([controller.signal,AbortSignal.timeout(20000)]);
        const res=await fetch('/api/stream/analytics?'+query,{signal,credentials:'same-origin',cache:'no-store'});
        if(!res.ok) throw Error(res.status===422?'Choose a shorter range or larger interval.':res.status===401?'Sign in again.':res.status===404?'Restart the outdated API server.':res.status===403?'Access denied.':'Stream unavailable. Check the reader connection and migration 022.');
        const result=await res.json();
        if(active){save(result);fail('');}
      }catch(e){if(active){save(null);fail(e.name==='TimeoutError'?'Analytics timed out. Retry with a shorter range.':e.message);}}
      busy=false;
      if(active)timer=setTimeout(update,requested===latestRevision.current?15000:250);
    }
    timer=setTimeout(update,250);
    reload.current=update;
    return ()=>{active=false;reload.current=null;controller.abort();clearTimeout(timer);};
  },[filters,revision,user?.user_id,user?.role]);
  return <main className="rt">
    {!lab && <Link to="/app/intelligence"><ArrowLeft size={14}/> Business Intelligence</Link>}
    <header><h1>{overview?'Business overview':'Real-Time Analytics'}</h1><button className="button secondary" onClick={()=>refresh(n=>n+1)}><RefreshCw size={15}/> Refresh</button></header>
    <div className="rt-controls">
      <label>Time range<select {...field('window')}>{Object.entries(periods).map(([v,n])=><option value={v} key={v}>{n}</option>)}</select></label>
      {filters.window==='custom' && <><label>From<input type="datetime-local" {...field('start')}/></label><label>To<input type="datetime-local" {...field('end')}/></label></>}
      <label>UTC intervals<select {...field('interval')}>{['minute','hour','day','week','month'].map(k=><option key={k}>{k}</option>)}</select></label>
      <label>Currency<select {...field('currency')}><option>EUR</option><option>GBP</option></select></label>
    </div>
    {error?<section role="alert" className="panel">Unavailable · {error}</section>:!data?
      <div role="status" className="rt-loading">Loading analytics…</div>:<Report data={data} currency={filters.currency} connection={stream.connection}/>}
    {overview?<Link to="/app/intelligence/live">View live event feed →</Link>:<>
    <h2>Live Event Feed</h2>
    <div className="rt-controls">
      <label>Search<input type="search" placeholder="Event or entity ID" {...field('search')}/></label>
      <label>Topic<select {...field('topic')}><option value="">All topics</option>{groups.map(k=><option key={k}>retail.{k}</option>)}</select></label>
      <label>Event type<input placeholder="orders.created" {...field('kind')}/></label>
      <label>Status<select {...field('status')}><option value="">All statuses</option>{['pending','retry','published','processed','failed'].map(k=><option key={k}>{k}</option>)}</select></label>
    </div>
    {data && <div className="panel rt-feed">{!data.feed.length?<p>No matching events.</p>:<table><thead><tr>
      {['Time','Event type','Topic','Entity ID','Status','Duration','Event ID'].map(k=><th key={k}>{k}</th>)}
      </tr></thead><tbody>{data.feed.map(r=><tr key={r.id}><td>{stamp(r.occurred)}</td><td>{r.topic}</td><td>{r.kind}</td>
        <td>{r.entity_id}</td><td>{r.status}</td><td>{r.duration_ms==null?'—':r.duration_ms+' ms'}</td><td>{r.id}</td></tr>)}</tbody></table>}</div>}
    </>}
  </main>;
}
