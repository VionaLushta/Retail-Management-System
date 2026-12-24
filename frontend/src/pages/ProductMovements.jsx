import React, { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useApp } from '../contexts/AppContext';
import { Badge, Empty, PageHeading, Pagination, ResourceState, Stat } from '../components/UI';

const stages = {
  pending:'Pending · allocation unconfirmed', reserved:'Reserved', confirmed:'Confirmed', preparing:'Preparing / packaging',
  assigned_to_courier:'Assigned to courier', ready:'Ready for dispatch', handed_over:'Pickup recorded', out_for_delivery:'Out for delivery',
  delivered:'Delivered', failed:'Failed delivery', rescheduled:'Rescheduled', cancelled:'Cancelled',
  awaiting_receipt:'Return marked by courier · receipt pending', restocked:'Received and restocked',
  received_not_restocked:'Received · not restocked',
};
const eventNames = ['order_placed','order_pending','order_confirmed','order_processing','order_delivered','order_cancelled',
  ...['registered','ready','assigned','accepted','picked_up','in_transit','out_for_delivery','delivered','failed','rescheduled','returned'].map(value=>'shipment_'+value),
  'confirmed','processing','shipped','delivered','cancelled','restocked','received_not_restocked'];
const label = value => stages[value] || value.replaceAll('_',' ');
const historical = new Set(['delivered','cancelled','restocked','received_not_restocked']);
const date = value => value ? new Date(value).toLocaleString() : 'Not recorded';

export default function ProductMovements() {
  const { api } = useApp();
  const [params] = useSearchParams();
  const product = params.get('product_id') || '';
  const view = product ? 'history' : (params.get('view') === 'history' ? 'history' : 'current');
  const [draft, setDraft] = useState({search:'',product_id:product,status:'',start:'',end:''});
  const [filters, setFilters] = useState({});
  const [page, setPage] = useState(1);
  const [ledgerPage, setLedgerPage] = useState(1);
  const [revision, retry] = useState(0);
  const [state, setState] = useState({loading:true});
  const [ledger, setLedger] = useState({loading:true});
  const [exporting, setExporting] = useState(false);
  const [downloadError, setDownloadError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    let pending = false;
    async function load() {
      if (pending) return;
      pending = true;
      try {
        const data = await api.productMovements({...filters, product_id:product || filters.product_id, view, page},controller.signal);
        if (!controller.signal.aborted) setState({data});
      } catch (error) {
        if (!controller.signal.aborted) setState({error:error.message});
      } finally { pending = false; }
    }
    setState({loading:true});
    load();
    const timer = setInterval(load,10000);
    return () => { controller.abort(); clearInterval(timer); };
  },[api,filters,product,view,page,revision]);
  useEffect(() => {
    if (!product) return;
    const controller = new AbortController();
    setLedger({loading:true});
    api.inventoryHistory(product,ledgerPage,controller.signal).then(data => {
      if (!controller.signal.aborted) setLedger({data});
    },error => {
      if (!controller.signal.aborted) setLedger({error:error.message});
    });
    return () => controller.abort();
  },[api,product,ledgerPage,revision]);

  async function download(format) {
    setExporting(true);
    setDownloadError('');
    try {
      const blob = await api.productMovements({...filters,product_id:product || filters.product_id,view,export:format});
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'product-movements.'+format;
      link.click();
      setTimeout(()=>URL.revokeObjectURL(url),1000);
    } catch (error) { setDownloadError(error.message); }
    finally { setExporting(false); }
  }

  const base = '/app/inventory/movements';
  return <>
    <p><Link className="text-link" to="/app/inventory">Back to Inventory</Link></p>
    <PageHeading title={product ? 'Product movement history' : 'Product Movement & Tracking'}
      description="Location is inferred from order-level records. Assignment alone does not confirm pickup."/>
    <div className="button-group">
      <Link className="button secondary" to={base}>Latest status</Link>
      <Link className="button secondary" to={base+'?view=history'}>Movement history</Link>
      {product && <Link className="button secondary" to={'/app/products/'+product}>Product details</Link>}
    </div>
    <p className="table-note">Warehouse balances reflect inventory records now. Delivery and return quantities are historical. A shipment marked returned does not increase stock.</p>
    <form className="panel table-toolbar" onSubmit={event=>{event.preventDefault();setFilters(draft);setPage(1);}}
      onReset={()=>{setDraft({search:'',product_id:product,status:'',start:'',end:''});setFilters({});setPage(1);}}>
      <label>Search movements<input maxLength={120} value={draft.search} placeholder="SKU, product, order or customer"
        onChange={event=>setDraft({...draft, search:event.target.value})}/></label>
      {!product && <label>Product ID<input inputMode="numeric" pattern="[0-9]+" value={draft.product_id}
        onChange={event=>setDraft({...draft,product_id:event.target.value})}/></label>}
      <label>Movement status<select value={draft.status} onChange={event=>setDraft({...draft,status:event.target.value})}>
        <option value="">All statuses</option>
        {(view==='history'?Array.from(new Set(eventNames)):Object.keys(stages)).map(value=><option key={value} value={value}>{label(value)}</option>)}
      </select></label>
      <label>From (UTC)<input type="date" value={draft.start} onChange={event=>setDraft({...draft,start:event.target.value})}/></label>
      <label>Through (UTC)<input type="date" min={draft.start || undefined} value={draft.end} onChange={event=>setDraft({...draft,end:event.target.value})}/></label>
      <button className="button primary">Apply movement filters</button>
      <button type="reset" className="button secondary">Reset movement filters</button>
      <button type="button" disabled={exporting} className="button secondary" onClick={()=>download('csv')}>Export CSV</button>
      <button type="button" disabled={exporting} className="button secondary" onClick={()=>download('xlsx')}>Export Excel</button>
    </form>
    {downloadError && <p role="alert">{downloadError}</p>}
    <ResourceState state={{...state,retry:()=>retry(value=>value+1)}}>{state.data && <>
      <div className="stats-grid">
        <Stat title="Warehouse units available" value={state.data.balance.available} note="Current balance for selected product or full catalog"/>
        <Stat title="Units reserved in inventory" value={state.data.balance.reserved} note="Current reservation ledger"/>
      </div>
      {view==='current' && <>
        <h2>Fulfillment quantities</h2>
        <div className="stats-grid">{Object.entries(stages).filter(([status])=>!historical.has(status)).map(([status,title])=>
          <Stat key={status} title={title} value={state.data.counts.find(row=>row.status===status)?.units ?? 0}
            note="Matching units at latest order or shipment stage"/>)}</div>
        <h2>Historical outcomes</h2>
        <div className="stats-grid">{Object.entries(stages).filter(([status])=>historical.has(status)).map(([status,title])=>
          <Stat key={status} title={title} value={state.data.counts.find(row=>row.status===status)?.units ?? 0}
            note={status==='delivered' ? 'Delivered units with no recorded return' : 'Matching order or receipt records'}/>)}</div>
      </>}
      {view==='history' && <p className="table-note">The same units can appear in multiple events. Event quantities must not be added together.</p>}
      {state.data.items.length ? <div className="table-scroll"><table aria-label="Product movements">
        <thead><tr>{['SKU / Product','Movement','Units','Order','Customer','Courier','Recorded at'].map(title=><th scope="col" key={title}>{title}</th>)}</tr></thead>
        <tbody>{state.data.items.map((row,index)=><tr key={row.event_id+':'+index}>
          <td><Link className="text-link" to={base+'?product_id='+row.product_id}>{row.sku}</Link><br/>{row.description}</td>
          <td><Badge>{label(row.status)}</Badge></td><td>{row.quantity}</td>
          <td><Link className="text-link" to={'/app/orders/'+row.order_id}>#{row.order_id}</Link></td>
          <td>{row.customer ? <Link className="text-link" to={row.customer_id
            ? '/app/customers/'+row.customer_id : '/app/orders/'+row.order_id+'#order-customer'}>{row.customer}</Link> : 'Not recorded'}</td>
          <td>{row.courier || row.courier_company ? <Link className="text-link" to={'/app/orders/'+row.order_id+'#order-courier'}>
            {row.courier || row.courier_company}</Link> : 'Not recorded'}</td>
          <td>{date(row.occurred_at)}</td>
        </tr>)}</tbody>
      </table></div> : <Empty title="No matching product movements"/>}
      <Pagination page={page} total={state.data.total} size={state.data.page_size} onPage={setPage}/>
    </>}</ResourceState>
    {product && <section className="panel"><h2>Warehouse inventory transactions</h2>
      <ResourceState state={{...ledger,retry:()=>retry(value=>value+1)}}>{ledger.data && <>
        {ledger.data.items.length ? <div className="table-scroll"><table aria-label="Warehouse inventory transactions">
          <thead><tr><th>Recorded at</th><th>Operation</th><th>Before</th><th>After</th></tr></thead>
          <tbody>{ledger.data.items.map(row=><tr key={row.adjustment_id}><td>{date(row.changed_at)}</td>
            <td>{label(row.operation)}</td><td>{row.previous_quantity}</td><td>{row.new_quantity}</td></tr>)}</tbody>
        </table></div> : <Empty title="No warehouse inventory transactions"/>}
        <Pagination page={ledgerPage} total={ledger.data.total} size={ledger.data.page_size} onPage={setLedgerPage}/>
      </>}</ResourceState>
    </section>}
  </>;
}
